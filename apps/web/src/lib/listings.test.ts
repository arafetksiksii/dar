import { describe, expect, it } from "vitest";
import { moveTo, textProblems } from "./listings";

describe("textProblems", () => {
  it("passes text inside the limits", () => {
    expect(textProblems("instagram", "Appartement S+2 à La Marsa #marsa")).toEqual([]);
  });
  it("refuses empty text", () => {
    expect(textProblems("facebook", "   ")).toEqual(["the text is empty"]);
  });
  it("counts characters as code points, as the API does", () => {
    // 2200 emoji are 4400 UTF-16 units but 2200 code points: inside Instagram's limit.
    expect(textProblems("instagram", "🏠".repeat(2200))).toEqual([]);
    expect(textProblems("instagram", "a".repeat(2201))).toEqual(["2201 characters, Instagram takes 2200"]);
  });
  it("counts hashtags only where the destination limits them", () => {
    const tags = Array.from({ length: 31 }, (_, i) => `#tag${i}`).join(" ");
    expect(textProblems("instagram", tags)).toEqual(["31 hashtags, Instagram takes 30"]);
    expect(textProblems("facebook", tags)).toEqual([]);
  });
  it("reads Arabic hashtags and ignores a # inside a word", () => {
    const text = `${Array.from({ length: 30 }, () => "#تونس").join(" ")} a#b`;
    expect(textProblems("instagram", text)).toEqual([]);
    expect(textProblems("instagram", `${text} #مرسى`)).toEqual(["31 hashtags, Instagram takes 30"]);
  });
});

describe("moveTo", () => {
  const ids = ["a", "b", "c", "d"];
  it("makes a photo the cover", () => expect(moveTo(ids, "c", 0)).toEqual(["c", "a", "b", "d"]));
  it("moves one later", () => expect(moveTo(ids, "a", 1)).toEqual(["b", "a", "c", "d"]));
  it("clamps past the end", () => expect(moveTo(ids, "b", 9)).toEqual(["a", "c", "d", "b"]));
  it("leaves the order alone for an unknown id", () => expect(moveTo(ids, "z", 0)).toBe(ids));
});
