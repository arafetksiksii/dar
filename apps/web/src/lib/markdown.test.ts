import { describe, expect, it } from "vitest";
import { renderMarkdown } from "./markdown";

describe("renderMarkdown", () => {
  it("renders headings, lists and emphasis", () => {
    expect(renderMarkdown("# Rules\n\n- Never share an **owner's** number\n- Viewings *after* 9:00")).toBe(
      "<h2>Rules</h2>\n<ul>\n<li>Never share an <strong>owner&#39;s</strong> number</li>\n<li>Viewings <em>after</em> 9:00</li>\n</ul>",
    );
  });

  it("escapes HTML, so no tag or handler from the document survives", () => {
    const html = renderMarkdown('<script>alert(1)</script>\n<img src=x onerror="alert(1)">');
    expect(html).not.toMatch(/<script|<img/);
    expect(html).toContain("&lt;script&gt;");
  });

  it("links only to web and mail addresses", () => {
    expect(renderMarkdown("[site](https://dar.tn)")).toContain('<a href="https://dar.tn"');
    expect(renderMarkdown("[x](javascript:alert(1))")).not.toContain("<a");
    expect(renderMarkdown('[x](https://a.tn"onmouseover="alert(1))')).not.toMatch(/"onmouseover/);
  });

  it("leaves snake_case words alone", () => {
    expect(renderMarkdown("budget_max and min_rooms")).toBe("<p>budget_max and min_rooms</p>");
  });
});
