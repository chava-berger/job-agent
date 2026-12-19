import { expect, test, type Page } from "@playwright/test";

const PAGES: [string, string][] = [
  ["/", "שלום! מה עושים היום?"], ["/profile", "הפרופיל שלי"], ["/board", "לוח משרות"], ["/queue", "תור אישור"],
  ["/applications", "לוח הגשות"], ["/preferences", "העדפות חיפוש"], ["/tailor", "התאמה למשרה"], ["/documents", "מסמכים"],
];

const RESUME = `Dana Cohen
dana@example.com | 050-1234567 | Tel Aviv

SUMMARY
Backend developer with 5 years of Python experience.

EXPERIENCE
Senior Developer, Acme Ltd, 2020 - Present
- Built FastAPI services handling 1M requests a day
- Led migration to PostgreSQL

EDUCATION
B.Sc Computer Science, Tel Aviv University, 2014 - 2018

SKILLS
Python, FastAPI, PostgreSQL, Docker
`;

/** Script errors and failed requests. `allowed` lists responses a test expects, as "STATUS path". */
function collectErrors(page: Page, allowed: string[] = []): string[] {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => {
    if (m.type() === "error" && !m.text().startsWith("Failed to load resource")) errors.push(m.text());
  });
  page.on("response", (r) => {
    const entry = `${r.status()} ${new URL(r.url()).pathname}`;
    if (r.status() >= 400 && !allowed.includes(entry)) errors.push(entry);
  });
  return errors;
}

test("every page loads without errors and fits the screen", async ({ page }) => {
  const errors = collectErrors(page);
  for (const [path, heading] of PAGES) {
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1, name: heading })).toBeVisible();
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow, `${path} scrolls sideways`).toBeLessThanOrEqual(1);
  }
  expect(errors).toEqual([]);
});

test("navigation works on this screen size", async ({ page, isMobile }) => {
  await page.goto("/");
  const header = page.getByRole("banner");
  if (isMobile) {
    await expect(header.getByRole("link", { name: "לוח משרות" })).toBeHidden();
    await header.getByRole("button", { name: "תפריט" }).click();
  }
  await header.getByRole("link", { name: "לוח משרות" }).click();
  await expect(page).toHaveURL(/\/board$/);
  await expect(page.getByRole("heading", { level: 1, name: "לוח משרות" })).toBeVisible();
  if (isMobile) await expect(page.locator("#mobile-nav")).toHaveCount(0);  // the menu closes after navigating
});

test("upload a resume, tailor documents, queue and decline", async ({ page, request }, info) => {
  test.skip(info.project.name !== "desktop", "one full flow is enough");
  const errors = collectErrors(page, ["400 /api/profile/upload"]);  // the corrupt file below

  await page.goto("/profile");
  await page.locator('input[type="file"]').setInputFiles({ name: "cv.txt", mimeType: "text/plain", buffer: Buffer.from(RESUME) });
  await expect(page.locator('label:has-text("שם מלא") + input')).toHaveValue("Dana Cohen");
  await expect(page.locator('label:has-text("מיקום") + input')).toHaveValue("Tel Aviv");

  // a corrupt file gives a clear message instead of a server error
  await page.locator('input[type="file"]').setInputFiles({ name: "bad.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4 broken") });
  await expect(page.getByText("לא הצלחנו לקרוא את הקובץ")).toBeVisible();

  await page.goto("/tailor");
  await page.locator('label:has-text("שם התפקיד") + input').fill("Backend Engineer");
  await page.locator('label:has-text("חברה") + input').fill("Foo");
  await page.locator("textarea").first().fill("We need Python, FastAPI, Kubernetes and AWS. 3+ years of backend work.");
  await page.getByRole("button", { name: /בדיקת התאמה|ניתוח/ }).click();
  await expect(page.getByText("Kubernetes").first()).toBeVisible();

  const jobs = await (await request.get("/api/jobs")).json();
  const app = await (await request.post("/api/applications", { data: { job_id: jobs[0].id } })).json();
  expect(app.status).toBe("pending");

  await page.goto("/queue");
  await expect(page.getByText("Backend Engineer")).toBeVisible();
  await expect(page.getByRole("button", { name: "אישור והגשה" })).toBeEnabled();
  await page.getByRole("button", { name: "דחייה" }).click();
  await expect(page.getByText("התור ריק")).toBeVisible();
  expect(errors).toEqual([]);
});
