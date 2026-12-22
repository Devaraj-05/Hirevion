//! Chaos drills (B5, ADR-0103), compiled into debug builds only.
//!
//! `HV_CHAOS_UNPLUG=<camera|microphone>:<after s>:<for s>` "unplugs" the device the interview
//! uses `after` seconds into the proctor session, and plugs it back `for` seconds later. Windows'
//! own device-removed notification can't be faked from outside, so this injects the monitor's
//! `DeviceChanged` observations as the device watcher would report them. Everything after the
//! observation is real: the rules, the queue, the upload, the server and the timeline. Release
//! builds never compile this module.

use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Duration;

use hv_monitor::{CaptureDevice, DeviceChange, DeviceChangeKind, DeviceKind, Observation};

pub const UNPLUG_VARIABLE: &str = "HV_CHAOS_UNPLUG";

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct UnplugPlan {
    pub kind: DeviceKind,
    pub after: Duration,
    pub lasting: Duration,
}

/// `camera:30:20` and the like; anything else is no plan.
pub fn parse(value: &str) -> Option<UnplugPlan> {
    let mut parts = value.trim().split(':');
    let kind = match parts.next()? {
        "camera" => DeviceKind::Camera,
        "microphone" | "mic" => DeviceKind::Microphone,
        _ => return None,
    };
    let after = parts.next()?.parse::<u64>().ok()?;
    let lasting = parts.next()?.parse::<u64>().ok()?;
    if parts.next().is_some() || lasting == 0 {
        return None;
    }
    Some(UnplugPlan {
        kind,
        after: Duration::from_secs(after),
        lasting: Duration::from_secs(lasting),
    })
}

pub fn plan_from_env() -> Option<UnplugPlan> {
    std::env::var(UNPLUG_VARIABLE)
        .ok()
        .as_deref()
        .and_then(parse)
}

/// One change of the unplugged device, as the device watcher reports it.
pub fn change(kind: DeviceKind, name: &str, change: DeviceChangeKind, at_ms: i64) -> Observation {
    Observation::DeviceChanged(DeviceChange {
        at_ms,
        change,
        device: CaptureDevice {
            kind,
            id: format!("chaos:{name}"),
            name: name.to_owned(),
        },
        remaining: usize::from(change == DeviceChangeKind::Connected),
    })
}

/// The running drill; dropping it (the proctor session ending) cancels what hasn't happened.
pub struct Unplug {
    stop: Arc<AtomicBool>,
}

impl Drop for Unplug {
    fn drop(&mut self) {
        self.stop.store(true, Ordering::SeqCst);
    }
}

/// Starts the drill: after `plan.after`, the device in use (as `active` names it) goes; after
/// `plan.lasting`, it comes back. `observe` hands each observation to the rules.
pub fn spawn(
    plan: UnplugPlan,
    now_ms: impl Fn() -> i64 + Send + 'static,
    active: impl Fn(DeviceKind) -> Option<String> + Send + 'static,
    observe: impl Fn(&Observation) + Send + 'static,
) -> Option<Unplug> {
    let stop = Arc::new(AtomicBool::new(false));
    let flag = stop.clone();
    let spawned = std::thread::Builder::new()
        .name("hv-chaos-unplug".into())
        .spawn(move || {
            if !wait(&flag, plan.after) {
                return;
            }
            let name = active(plan.kind).unwrap_or_else(|| "chaos device".to_owned());
            eprintln!("chaos: unplugging {:?} {name:?}", plan.kind);
            observe(&change(
                plan.kind,
                &name,
                DeviceChangeKind::Disconnected,
                now_ms(),
            ));
            // Plugged back even if the session ended meanwhile is moot: the rules are gone.
            if wait(&flag, plan.lasting) {
                eprintln!("chaos: plugging {:?} {name:?} back", plan.kind);
                observe(&change(
                    plan.kind,
                    &name,
                    DeviceChangeKind::Connected,
                    now_ms(),
                ));
            }
        });
    match spawned {
        Ok(_) => Some(Unplug { stop }),
        Err(error) => {
            eprintln!("chaos: the unplug drill couldn't start: {error}");
            None
        }
    }
}

/// Sleeps `total` in short steps; false as soon as the drill is cancelled.
fn wait(stop: &AtomicBool, total: Duration) -> bool {
    let step = Duration::from_millis(100);
    let mut left = total;
    while !left.is_zero() {
        if stop.load(Ordering::SeqCst) {
            return false;
        }
        let nap = left.min(step);
        std::thread::sleep(nap);
        left -= nap;
    }
    !stop.load(Ordering::SeqCst)
}

#[cfg(test)]
mod tests {
    use std::sync::Mutex;
    use std::sync::mpsc::channel;

    use super::*;

    #[test]
    fn plans_are_read_from_the_variable() {
        assert_eq!(
            parse("camera:30:20"),
            Some(UnplugPlan {
                kind: DeviceKind::Camera,
                after: Duration::from_secs(30),
                lasting: Duration::from_secs(20),
            })
        );
        assert_eq!(
            parse(" mic:0:5 ").map(|plan| plan.kind),
            Some(DeviceKind::Microphone)
        );
        for wrong in [
            "",
            "camera",
            "camera:30",
            "camera:x:20",
            "speaker:1:1",
            "camera:1:0",
            "camera:1:2:3",
        ] {
            assert_eq!(parse(wrong), None, "{wrong}");
        }
    }

    #[test]
    fn the_device_in_use_goes_then_comes_back() {
        let (sender, received) = channel();
        let sender = Mutex::new(sender);
        let drill = spawn(
            parse("camera:0:1").expect("a plan"),
            || 1_000,
            |_| Some("fake_device_0".to_owned()),
            move |observation| {
                let _ = sender.lock().expect("lock").send(observation.clone());
            },
        )
        .expect("started");
        let gone = received
            .recv_timeout(Duration::from_secs(5))
            .expect("unplugged");
        let back = received
            .recv_timeout(Duration::from_secs(5))
            .expect("plugged back");
        let Observation::DeviceChanged(gone) = gone else {
            panic!("a device change")
        };
        let Observation::DeviceChanged(back) = back else {
            panic!("a device change")
        };
        assert_eq!(
            (gone.change, back.change),
            (DeviceChangeKind::Disconnected, DeviceChangeKind::Connected)
        );
        assert_eq!(gone.device, back.device, "the same device, by id");
        assert_eq!(gone.device.name, "fake_device_0");
        assert_eq!((gone.remaining, back.remaining), (0, 1));
        drop(drill);
    }

    #[test]
    fn a_session_that_ends_first_cancels_the_drill() {
        let (sender, received) = channel::<Observation>();
        let sender = Mutex::new(sender);
        let drill = spawn(
            parse("camera:2:1").expect("a plan"),
            || 0,
            |_| None,
            move |observation| {
                let _ = sender.lock().expect("lock").send(observation.clone());
            },
        );
        drop(drill);
        assert!(
            received.recv_timeout(Duration::from_secs(3)).is_err(),
            "nothing injected"
        );
    }
}
