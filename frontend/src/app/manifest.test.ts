import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import manifest from "./manifest";

const publicDir = path.resolve(__dirname, "../../public");

describe("manifest", () => {
  const m = manifest();

  it("meets Chrome's install criteria", () => {
    expect(m.name).toBeTruthy();
    expect(m.start_url).toBe("/today");
    expect(m.display).toBe("standalone");
    const plain = m.icons!.filter((i) => i.purpose === "any").map((i) => i.sizes);
    expect(plain).toEqual(expect.arrayContaining(["192x192", "512x512"]));
  });

  it("points at icons that exist in the declared size", () => {
    for (const icon of m.icons!) {
      const png = readFileSync(path.join(publicDir, icon.src));
      expect(`${png.readUInt32BE(16)}x${png.readUInt32BE(20)}`, icon.src).toBe(icon.sizes);
    }
  });
});
