import { afterEach, describe, expect, it, vi } from "vitest";
import {
  ApiError,
  changedFields,
  configureApi,
  conversationQuery,
  devUserId,
  errorMessage,
  listAgencies,
  propertyQuery,
  sendReply,
  setAgency,
  tokenExpiry,
} from "./api";

const b64 = (value: object) => btoa(JSON.stringify(value)).replace(/=+$/, "").replace(/\+/g, "-").replace(/\//g, "_");
const jwt = (claims: object) => `${b64({ alg: "EdDSA" })}.${b64(claims)}.sig`;

describe("errorMessage", () => {
  it("passes on a plain detail", () => {
    expect(errorMessage({ detail: "No such agency." }, 404)).toBe("No such agency.");
  });
  it("names each invalid field", () => {
    const body = { detail: [{ loc: ["body", "price"], msg: "Input should be greater than 0" }] };
    expect(errorMessage(body, 422)).toBe("price: Input should be greater than 0");
  });
  it("falls back to the status", () => {
    expect(errorMessage(null, 502)).toBe("Request failed (502).");
  });
});

describe("tokenExpiry", () => {
  it("reads exp", () => expect(tokenExpiry(jwt({ exp: 1700000000 }))).toBe(1700000000));
  it("gives 0 for a broken token", () => expect(tokenExpiry("nonsense")).toBe(0));
});

describe("propertyQuery", () => {
  it("leaves out empty filters", () => {
    expect(propertyQuery({ deal: "rent", status: "", city: " Tunis ", max_price: "", min_rooms: "2" })).toBe(
      "?deal=rent&city=Tunis&min_rooms=2",
    );
    expect(propertyQuery({})).toBe("");
  });
});

describe("devUserId", () => {
  it("fits the API's header pattern", () => expect(devUserId("  Sami Ben Ali! ")).toBe("sami-ben-ali"));
});

describe("requests", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("sends the token and the agency, and reuses a token until it nears expiry", async () => {
    const fetchMock = vi.fn(async () => Response.json([]));
    vi.stubGlobal("fetch", fetchMock);
    const fetchToken = vi.fn(async () => jwt({ exp: Date.now() / 1000 + 900 }));
    configureApi({ credentials: { mode: "auth", fetchToken }, onSignedOut: () => {} });
    setAgency("agency-1");
    await listAgencies();
    await listAgencies();
    expect(fetchToken).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/me/agencies");
    expect(init.headers).toMatchObject({ Authorization: expect.stringMatching(/^Bearer /), "X-Agency-Id": "agency-1" });
  });

  it("signs out and throws the API's reason on a 401", async () => {
    vi.stubGlobal("fetch", async () => Response.json({ detail: "Sign in to use Dar." }, { status: 401 }));
    const onSignedOut = vi.fn();
    configureApi({ credentials: { mode: "dev", userId: "sami" }, onSignedOut });
    await expect(listAgencies()).rejects.toEqual(new ApiError("Sign in to use Dar.", 401, null));
    expect(onSignedOut).toHaveBeenCalled();
  });
});

describe("changedFields", () => {
  it("keeps only what moved, including a cleared field", () => {
    const before = { title: "Villa", rooms: 4, area: "Marsa" as string | null, features: ["pool"] };
    const after = { title: "Villa", rooms: 5, area: null, features: ["pool"] };
    expect(changedFields(before, after)).toEqual({ rooms: 5, area: null });
  });
});

describe("sendReply", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("posts the text with the key it is given", async () => {
    const fetchMock = vi.fn(async () => Response.json({}, { status: 201 }));
    vi.stubGlobal("fetch", fetchMock);
    configureApi({ credentials: { mode: "dev", userId: "sami" }, onSignedOut: () => {} });
    await sendReply("c1", "key-12345678", "Aslema");
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/conversations/c1/messages");
    expect(JSON.parse(String(init.body))).toEqual({ idempotency_key: "key-12345678", text: "Aslema" });
  });
});

describe("conversationQuery", () => {
  it("sends only the filters that are on", () => {
    expect(conversationQuery({ open: true, mine: false, unanswered: true })).toBe("?open=true&unanswered=true");
    expect(conversationQuery({})).toBe("");
  });
});
