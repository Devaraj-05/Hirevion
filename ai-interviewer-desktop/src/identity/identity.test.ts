import { describe, expect, it } from "vitest";
import type { Briefing, IdentityAsked } from "../native/commands";
import type { FaceObservation } from "../vision/types";
import { identityAfter, NOT_ASKED, nextPhoto } from "./asked";
import { between, firstBox, pixelsOf, SMALLEST, within, withKey } from "./cover";
import { toBase64 } from "./picture";
import { documentIssues, faceIssues, LIMITS, mayUse, measure } from "./quality";
import { nextStill, type Taken, totalSeconds } from "./stills";

const ASKED: IdentityAsked = {
  mode: "photo_and_id",
  documents: ["driving_licence", "voter_id"],
  taken: [],
  other_way: false,
};
const briefing = (purposes: string[], asked: IdentityAsked | undefined = ASKED) =>
  ({
    identity_check: asked,
    notice: { items: purposes.map((purpose) => ({ purpose })) },
  }) as unknown as Pick<Briefing, "identity_check" | "notice">;
const BOTH = briefing(["camera", "identity_photo", "identity_document"]);

describe("what is left to do once the candidate has answered", () => {
  it("follows their answer, never the other way round", () => {
    expect(identityAfter(BOTH, [])).toEqual(ASKED);
    expect(identityAfter(BOTH, ["identity_document"]).mode).toBe("photo");
    expect(identityAfter(BOTH, ["identity_photo"])).toEqual(NOT_ASKED);
    expect(identityAfter(briefing(["identity_photo"]), []).mode).toBe("photo");
  });

  it("asks for nothing when the interview, or an older server, doesn't", () => {
    expect(identityAfter(briefing(["camera"]), []).mode).toBe("off");
    const older = { notice: BOTH.notice } as Pick<Briefing, "identity_check" | "notice">;
    expect(identityAfter(older, []).mode).toBe("off");
  });

  it("brings the ID back when they change their mind", () => {
    // The briefing after an earlier no still says `photo`.
    const before = briefing(["identity_photo", "identity_document"], { ...ASKED, mode: "photo" });
    expect(identityAfter(before, []).mode).toBe("photo_and_id");
  });

  it("asks for the face, then the ID, then nothing", () => {
    expect(nextPhoto(ASKED)).toBe("face");
    expect(nextPhoto({ ...ASKED, taken: ["face"] })).toBe("document");
    expect(nextPhoto({ ...ASKED, taken: ["face", "document"] })).toBeNull();
    expect(nextPhoto({ ...ASKED, mode: "photo", taken: ["face"] })).toBeNull();
    expect(nextPhoto(NOT_ASKED)).toBeNull();
  });
});

/** Pixels from a function of x and y, 0 to 255. */
function picture(width: number, height: number, light: (x: number, y: number) => number) {
  const data = new Uint8ClampedArray(width * height * 4);
  for (let y = 0; y < height; y += 1) {
    for (let x = 0; x < width; x += 1) {
      const at = (y * width + x) * 4;
      data.fill(light(x, y), at, at + 3);
      data[at + 3] = 255;
    }
  }
  return { data, width, height };
}
const print = (x: number, y: number) => (((x >> 2) + (y >> 2)) % 2 ? 60 : 190);
const soft = (x: number) => 120 + 40 * Math.sin(x / 40);
const seen = (faces: number): FaceObservation[] =>
  Array.from({ length: 6 }, (_, index) => ({
    t: index * 200,
    faces: Array.from({ length: faces }, () => ({
      x: 0.35,
      y: 0.25,
      width: 0.3,
      height: 0.45,
      score: 0.95,
    })),
    frame: { meanLuma: 0.5, stdLuma: 0.2, edgeEnergy: 0.2 },
  })) as unknown as FaceObservation[];

describe("whether a photo is clear enough", () => {
  it("measures light, sharpness and glare", () => {
    const sharp = measure(picture(160, 90, print), 1);
    const blurred = measure(picture(160, 90, soft));
    expect(sharp.sharpness).toBeGreaterThan(LIMITS.documentSharpness);
    expect(blurred.sharpness).toBeLessThan(LIMITS.faceSharpness);
    expect(sharp.brightness).toBeCloseTo(125 / 255, 1);
    expect(sharp.faces).toBe(1);
    expect(blurred.faces).toBeNull();
    const lamp = measure(picture(160, 90, (x, y) => (x < 30 && y < 40 ? 255 : print(x, y))));
    expect(lamp.glare).toBeCloseTo((30 * 40) / (160 * 90), 3);
    expect(measure({ data: new Uint8ClampedArray(), width: 0, height: 0 }).sharpness).toBe(0);
  });

  it("tells what is wrong with a photo of an ID", () => {
    expect(documentIssues(measure(picture(160, 90, print)))).toEqual([]);
    expect(documentIssues(measure(picture(160, 90, soft)))).toEqual(["blurred"]);
    expect(documentIssues(measure(picture(160, 90, () => 10)))).toEqual(["too_dark"]);
    const lamp = measure(picture(160, 90, (x, y) => (x < 40 && y < 40 ? 255 : print(x, y))));
    expect(documentIssues(lamp)).toEqual(["glare"]);
  });

  it("wants one face, and never says whose", () => {
    const clear = measure(picture(160, 90, print), 1);
    expect(faceIssues(clear, seen(1))).toEqual([]);
    expect(faceIssues(clear, seen(0))).toContain("no_face");
    expect(faceIssues(clear, seen(2))).toContain("multiple_faces");
    // The face module didn't start: the photo is judged by its light and sharpness alone.
    expect(faceIssues(clear, [])).toEqual([]);
    expect(faceIssues(measure(picture(160, 90, () => 12)), [])).toEqual(["too_dark"]);
  });

  it("holds a bad photo back at first, and never for good", () => {
    expect(mayUse([], 1)).toBe(true);
    expect(mayUse(["too_dark", "off_centre", "glare"], 1)).toBe(true);
    for (const issue of ["no_face", "multiple_faces", "blurred"] as const) {
      expect(mayUse([issue], 1)).toBe(false);
      expect(mayUse([issue], 2)).toBe(false);
      expect(mayUse([issue], 3)).toBe(true);
    }
  });
});

describe("the boxes over the number", () => {
  it("are drawn in any direction and stay inside the picture", () => {
    const box = between({ x: 0.7, y: 0.6 }, { x: 0.3, y: 0.5 });
    expect(box?.x).toBeCloseTo(0.3);
    expect(box?.width).toBeCloseTo(0.4);
    expect(between({ x: 0.5, y: 0.5 }, { x: 0.505, y: 0.5 })).toBeNull();
    expect(within({ x: 0.9, y: -1, width: 0.4, height: 0 })).toEqual({
      x: 0.6,
      y: 0,
      width: 0.4,
      height: SMALLEST,
    });
  });

  it("can be moved and resized with the keyboard", () => {
    const box = firstBox(0);
    expect(withKey(box, "ArrowRight", false)?.x).toBeCloseTo(box.x + 0.01);
    expect(withKey(box, "ArrowDown", true)?.height).toBeCloseTo(box.height + 0.01);
    expect(withKey(box, "Enter", false)).toBeNull();
    expect(firstBox(9).y + firstBox(9).height).toBeLessThanOrEqual(1);
  });

  it("cover whole pixels, rounded outwards", () => {
    expect(pixelsOf({ x: 0.101, y: 0.5, width: 0.1, height: 0.1 }, 100, 50)).toEqual({
      x: 10,
      y: 25,
      width: 11,
      height: 5,
    });
  });
});

describe("the stills during the interview", () => {
  const run = (total: number, from = 0, until = total, every = 5) => {
    const taken: Taken = {};
    const at: [string, number][] = [];
    for (let now = from; now < until; now += every) {
      const still = nextStill(now, total, taken);
      if (still) {
        taken[still] = now;
        at.push([still, now]);
      }
    }
    return at;
  };

  it("are near the start, in the middle and near the end", () => {
    const taken = run(1800);
    expect(taken.slice(0, 3)).toEqual([
      ["start", 20],
      ["middle", 900],
      ["end", 960],
    ]);
    expect(taken.at(-1)).toEqual(["end", 1710]);
  });

  it("has an end picture when the interview ends early", () => {
    expect(run(1800, 0, 1300).at(-1)?.[0]).toBe("end");
  });

  it("goes on after a reconnect in the second half, without a false start picture", () => {
    expect(run(1800, 1000)[0]).toEqual(["middle", 1000]);
  });

  it("takes none before the server says how long the interview is", () => {
    expect(nextStill(100, 0, {})).toBeNull();
    expect(totalSeconds(null, null)).toBe(0);
    expect(totalSeconds("2026-12-23T10:00:00Z", "2026-12-23T10:30:00Z")).toBe(1800);
  });
});

it("writes base64 for a photo of any size", () => {
  const bytes = Uint8Array.from({ length: 100_000 }, (_, index) => index % 256);
  expect(Uint8Array.from(atob(toBase64(bytes)), (c) => c.charCodeAt(0))).toEqual(bytes);
});
