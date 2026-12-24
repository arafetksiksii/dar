import { describe, expect, it } from "vitest";
import { readWindows, windowsText } from "./hours";

describe("working hours", () => {
  it("reads a day's windows and writes them back", () => {
    const read = readWindows("9:00-13:00, 14:30 - 18:00");
    expect(read).toEqual({ windows: [["09:00", "13:00"], ["14:30", "18:00"]] });
    expect(windowsText([["09:00:00", "13:00:00"]])).toBe("09:00-13:00");
  });

  it("reads an empty line as a day off and refuses a backwards window", () => {
    expect(readWindows("")).toEqual({ windows: [] });
    expect(readWindows("18:00-09:00")).toHaveProperty("error");
    expect(readWindows("nine to five")).toHaveProperty("error");
  });
});
