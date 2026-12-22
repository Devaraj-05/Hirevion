//! Top-level windows: titles per process, display affinity and the ways a window can hide.
//!
//! Titles are read with `InternalGetWindowText`, which doesn't send `WM_GETTEXT`, so a hung
//! application can never stall the monitor.

use std::collections::HashMap;
use std::ffi::c_void;

use windows::Win32::Foundation::{HWND, LPARAM, RECT};
use windows::Win32::Graphics::Dwm::{DWM_CLOAKED_APP, DWMWA_CLOAKED, DwmGetWindowAttribute};
use windows::Win32::UI::WindowsAndMessaging::{
    EnumWindows, GW_OWNER, GWL_EXSTYLE, GetWindow, GetWindowDisplayAffinity, GetWindowLongPtrW,
    GetWindowRect, GetWindowThreadProcessId, InternalGetWindowText, IsWindowVisible,
    WS_EX_APPWINDOW, WS_EX_LAYERED, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW, WS_EX_TOPMOST,
    WS_EX_TRANSPARENT,
};
use windows_core::BOOL;

use super::from_wide;
use crate::observation::WindowTraits;
use crate::track::WindowFacts;

/// Every top-level window, in z-order.
pub(crate) fn top_level() -> Vec<HWND> {
    unsafe extern "system" fn collect(hwnd: HWND, data: LPARAM) -> BOOL {
        // SAFETY: `data` is the address of the Vec in `top_level`, which outlives the
        // enumeration, and nothing else touches it meanwhile.
        let windows = unsafe { &mut *(data.0 as *mut Vec<HWND>) };
        windows.push(hwnd);
        BOOL::from(true)
    }
    let mut windows: Vec<HWND> = Vec::with_capacity(256);
    // SAFETY: the callback only pushes into `windows`, which lives until the call returns.
    let _ = unsafe { EnumWindows(Some(collect), LPARAM(&raw mut windows as isize)) };
    windows
}

/// The process that owns a window.
pub(crate) fn owner_pid(hwnd: HWND) -> u32 {
    let mut pid = 0u32;
    // SAFETY: `pid` is a live out-parameter; a stale HWND just yields 0.
    unsafe { GetWindowThreadProcessId(hwnd, Some(&raw mut pid)) };
    pid
}

/// A window's title, without sending it a message.
pub(crate) fn title(hwnd: HWND) -> String {
    let mut buffer = [0u16; 512];
    // SAFETY: `buffer` is a live, writable slice; the API writes at most its length.
    let length = unsafe { InternalGetWindowText(hwnd, &mut buffer) };
    from_wide(&buffer[..usize::try_from(length).unwrap_or(0).min(buffer.len())])
}

fn visible(hwnd: HWND) -> bool {
    // SAFETY: reads a window flag; a stale HWND yields false.
    unsafe { IsWindowVisible(hwnd) }.as_bool()
}

/// The non-empty titles of each process's visible top-level windows.
pub(crate) fn titles_by_pid() -> HashMap<u32, Vec<String>> {
    let mut titles: HashMap<u32, Vec<String>> = HashMap::new();
    for hwnd in top_level() {
        if !visible(hwnd) {
            continue;
        }
        let text = title(hwnd);
        if !text.is_empty() {
            titles.entry(owner_pid(hwnd)).or_default().push(text);
        }
    }
    for list in titles.values_mut() {
        list.sort();
        list.dedup();
    }
    titles
}

/// How a window behaves, from its extended style, whether another window owns it and why it is
/// cloaked. The taskbar shows an unowned window, unless its style says otherwise.
pub(crate) fn traits(ex_style: u32, owned: bool, cloaked: u32) -> WindowTraits {
    let has = |style: u32| ex_style & style != 0;
    WindowTraits {
        topmost: has(WS_EX_TOPMOST.0),
        layered: has(WS_EX_LAYERED.0),
        click_through: has(WS_EX_TRANSPARENT.0),
        no_taskbar: has(WS_EX_TOOLWINDOW.0)
            || (!has(WS_EX_APPWINDOW.0) && (has(WS_EX_NOACTIVATE.0) || owned)),
        self_cloaked: cloaked & DWM_CLOAKED_APP != 0,
    }
}

/// What the window tracker needs about each visible top-level window. `names` maps PIDs to
/// executable names.
pub(crate) fn scan(names: &HashMap<u32, String>) -> Vec<WindowFacts> {
    top_level()
        .into_iter()
        .filter(|hwnd| visible(*hwnd))
        .map(|hwnd| {
            let pid = owner_pid(hwnd);
            let mut affinity = 0u32;
            // SAFETY: `affinity` is a live out-parameter; failure leaves it 0.
            let _ = unsafe { GetWindowDisplayAffinity(hwnd, &raw mut affinity) };
            // SAFETY: reads a window long; a stale HWND yields 0.
            let ex_style = unsafe { GetWindowLongPtrW(hwnd, GWL_EXSTYLE) } as u32;
            let mut rect = RECT::default();
            // SAFETY: `rect` is a live out-parameter.
            let _ = unsafe { GetWindowRect(hwnd, &raw mut rect) };
            let mut cloaked = 0u32;
            // SAFETY: DWMWA_CLOAKED writes a DWORD into `cloaked`, whose size is passed.
            let _ = unsafe {
                DwmGetWindowAttribute(
                    hwnd,
                    DWMWA_CLOAKED,
                    (&raw mut cloaked).cast::<c_void>(),
                    u32::try_from(size_of::<u32>()).unwrap_or(4),
                )
            };
            // SAFETY: reads which window owns this one; none, or a stale HWND, is an error.
            let owned = unsafe { GetWindow(hwnd, GW_OWNER) }.is_ok_and(|o| !o.is_invalid());
            WindowFacts {
                hwnd: hwnd.0 as isize,
                pid,
                process_name: names.get(&pid).cloned().unwrap_or_default(),
                title: title(hwnd),
                visible: true,
                cloaked: cloaked != 0,
                display_affinity: affinity,
                traits: traits(ex_style, owned, cloaked),
                width: u32::try_from(rect.right.saturating_sub(rect.left)).unwrap_or(0),
                height: u32::try_from(rect.bottom.saturating_sub(rect.top)).unwrap_or(0),
            }
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_window_without_a_taskbar_button_is_told_by_its_styles() {
        assert_eq!(traits(0, false, 0), WindowTraits::default());
        assert!(traits(WS_EX_TOOLWINDOW.0, false, 0).no_taskbar);
        // A tool window stays out of the taskbar whatever else it asks for.
        assert!(traits(WS_EX_TOOLWINDOW.0 | WS_EX_APPWINDOW.0, false, 0).no_taskbar);
        assert!(traits(WS_EX_NOACTIVATE.0, false, 0).no_taskbar);
        assert!(!traits(WS_EX_NOACTIVATE.0 | WS_EX_APPWINDOW.0, false, 0).no_taskbar);
        // An owned window (a dialog) shares its owner's button.
        assert!(traits(0, true, 0).no_taskbar);
    }

    #[test]
    fn only_the_windows_own_process_makes_it_self_cloaked() {
        assert!(traits(0, false, DWM_CLOAKED_APP).self_cloaked);
        // 2: the shell (a suspended app, another desktop); 4: inherited from its owner.
        assert!(!traits(0, false, 2).self_cloaked);
        assert!(!traits(0, false, 4).self_cloaked);
        assert!(traits(WS_EX_TRANSPARENT.0 | WS_EX_TOPMOST.0, false, 0).click_through);
    }
}
