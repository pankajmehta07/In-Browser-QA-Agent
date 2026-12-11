import crypto from "node:crypto";
export async function extractPageInventory(page) {
  const data = await page.evaluate(() => {
    const elements = [...document.querySelectorAll("a[href],button,input:not([type=hidden]),select,textarea,h1,h2,[role=button]")].filter(element => {
      const rect = element.getBoundingClientRect();
      return rect.width && rect.height && getComputedStyle(element).visibility !== "hidden";
    });
    const controls = elements.slice(0, 150).map(element => {
      const tag = element.tagName.toLowerCase();
      const name = (element.getAttribute("aria-label") || element.getAttribute("aria-labelledby")?.split(/\s+/).map(id => document.getElementById(id)?.textContent || "").join(" ") || element.labels?.[0]?.textContent || element.textContent || element.getAttribute("placeholder") || "").trim().replace(/\s+/g, " ").slice(0, 120);
      const role = element.getAttribute("role") || ({ a: "link", button: "button", select: "combobox", h1: "heading", h2: "heading" }[tag]) || (element.type === "checkbox" ? "checkbox" : "textbox");
      return { tag, role, name, type: element.type || null, required: Boolean(element.required), href: tag === "a" ? element.href : null,
        selector: element.id ? `#${CSS.escape(element.id)}` : null };
    }).filter(control => control.name);
    return { url: location.href, title: document.title, controls };
  });
  data.controls = data.controls.map((control, index, controls) => ({ ...control,
    id: crypto.createHash("sha256").update(`${data.url}|${control.role}|${control.name}|${index}`).digest("hex").slice(0, 16),
    ambiguous: !control.selector && controls.filter(item => item.role === control.role && item.name === control.name).length > 1,
  }));
  return data;
}
