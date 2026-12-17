# Job Agent

אייג'נט אישי לחיפוש עבודה: מוצא משרות, נותן ציון התאמה, ומכין קו"ח ומכתב מקדים מותאמים לכל משרה. שום דבר לא נשלח בלי אישור ידני.

**מצב נוכחי: שלב 2, חיפוש והתאמה.**

## שלב 1: פרופיל ומסמכים

- **העלאת קו"ח** (PDF / DOCX / TXT) וחילוץ לפרופיל מובנה: פרטים, תקציר, ניסיון, השכלה, כישורים, שפות.
- **עריכת פרופיל**. הפרופיל הוא מקור האמת היחיד לכל מסמך.
- **בדיקת התאמה למשרה**: ציון 0-100, מילות מפתח שקיימות וחסרות, פער כישורים (דרישות חובה), והצעות.
- **קו"ח מותאם למשרה**: סדר וניסוח הבולטים והכישורים מותאמים למשרה, נשמר כגרסה.
- **מכתב מקדים** בשלושה טונים (מקצועי, ידידותי, בטוח בעצמו), 150-200 מילים, עם עריכה.
- **ייצוא PDF ו-DOCX** בעברית (ימין לשמאל) ובאנגלית.
- **תרגום פרופיל** עברית ↔ אנגלית (דורש מפתח AI).
- **מעקב שימוש ועלויות** לכל קריאה למודל (`GET /api/usage`).

### בלי פרטים שלא מופיעים בפרופיל
כל טקסט שנוצר עובר בדיקה: משפט או בולט שמכניס מספר או כישור שלא קיימים בפרופיל נדחה, ובמקומו נשאר הנוסח המקורי (או שהמכתב נכתב מחדש). שמות תפקידים, חברות ותאריכים תמיד נלקחים מהפרופיל עצמו, לא מהמודל. כל דחייה מוצגת כאזהרה ליד המסמך.

### מצבי עבודה
- **עם Gemini** (`GEMINI_API_KEY` מוגדר): חילוץ, ניסוח, מכתבים ומילות מפתח בעזרת Gemini (ברירת מחדל `gemini-3.6-flash`, אפשר לשנות ב-`.env`).
- **עם Claude** (`ANTHROPIC_API_KEY` מוגדר): Claude Sonnet 5.5 לכתיבה ו-Claude Haiku 5.5 למילות מפתח. אם מוגדרים שני המפתחות, Claude נבחר אלא אם `LLM_PROVIDER=gemini`.
- **מצב בסיסי** (בלי מפתח): חילוץ לפי כללים, מילות מפתח לפי מילון, קו"ח עם סידור מחדש בלבד ומכתב מתבנית. שימושי לפיתוח ולבדיקות, אבל האיכות נמוכה יותר.

## שלב 2: חיפוש והתאמה

- **העדפות חיפוש**: תפקידים, מיקומים, אופן עבודה, סוג משרה, רמת ניסיון, שכר מינימלי, חברות מועדפות וחסומות, מילים שמסננות כותרת, וציון מינימלי להצגה.
- **מקורות משרות**: עמודי קריירה של חברות ב-Comeet, Greenhouse ו-Lever, דרך ממשקי המשרות הפומביים שלהם. כל מחבר מממש את אותו ממשק (`services/connectors.py`), כך שקל להוסיף מקורות.
- **סריקה מתוזמנת** פעמיים ביום (ברירת מחדל 07:00 ו-16:00, שעון ישראל), וגם כפתור "סריקה עכשיו". משרה כפולה (חברה + תפקיד + מיקום) נשמרת פעם אחת.
- **סינון קשיח** לפי ההעדפות, ואז **ציון 0-100 עם סיבות בעד ונגד**. עם מפתח AI, המשרות המובילות (עד `MAX_AI_SCORES_PER_SCAN`) מקבלות ציון מהמודל; בלי מפתח, ציון לפי מילות מפתח והתאמת כותרת.
- **לוח משרות** ממוין לפי ציון, עם "מעניין" / "לא מתאים", והכנת קו"ח ומכתב לכל משרה בלחיצה.
- **הכנת מסמכים אוטומטית** (אופציונלי) למשרות מעל ציון שנקבע.
- **סיכום יומי** (07:30): נשמר באפליקציה, ונשלח במייל או בטלגרם אם הוגדרו בקובץ `.env`.

### איך מוצאים את המזהה של מקור
- **Greenhouse**: בכתובת `boards.greenhouse.io/<שם>` או `job-boards.greenhouse.io/<שם>`, המזהה הוא `<שם>`.
- **Lever**: בכתובת `jobs.lever.co/<שם>`, המזהה הוא `<שם>`.
- **Comeet**: בעמוד המשרות של החברה מופיעים בקוד המקור `company-uid` ו-`token` (מזהה וטוקן פומביים שהחברה מפרסמת לעמוד שלה).

הסריקה והשולח היומי רצים בתוך תהליך השרת (APScheduler), כך שהשרת צריך לרוץ בשעות הסריקה. תור Redis יחליף את זה כשיהיה צורך.

## הרצה מקומית

דרוש: Python 3.12+, Node 20+, ולייצוא PDF: ספריות Pango (`apt install libpango-1.0-0 libpangoft2-1.0-0`, או `brew install pango`).

```bash
# שרת
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env          # להדביק GEMINI_API_KEY או ANTHROPIC_API_KEY
uvicorn app.main:app --reload --port 8000

# ממשק (בטרמינל נוסף)
cd frontend
npm install
npm run dev                   # http://localhost:3000
```

ברירת המחדל היא SQLite בקובץ `backend/data/`. ל-PostgreSQL: `docker compose up -d` ולהגדיר `DATABASE_URL` ב-`.env`. עמודות חדשות נוספות אוטומטית למסד קיים בעליית השרת.

בדיקות: `cd backend && pytest`

## מבנה

```
backend/app/
  main.py            FastAPI
  llm.py             עטיפה ל-Claude ול-Gemini: structured outputs ומעקב עלויות
  models.py          טבלאות: profile, job, match_report, document, llm_usage
  schemas.py         ProfileData ושאר הסכמות
  routers/           profile, jobs, documents
  services/
    text_extract.py  PDF/DOCX → טקסט
    resume_parser.py טקסט → פרופיל (AI או כללים)
    keywords.py      מילות מפתח מתיאור משרה
    matching.py      ציון התאמה ופער כישורים
    grounding.py     בדיקה שאין פרטים מומצאים
    tailoring.py     קו"ח מותאם
    cover_letter.py  מכתב מקדים
    translate.py     תרגום עברית ↔ אנגלית
    export.py        HTML / PDF / DOCX
    documents.py     יצירת קו"ח ומכתב למשרה (API וסריקות)
    connectors.py    Comeet / Greenhouse / Lever
    search.py        סינון קשיח וציון משרות
    scan.py          סריקה: שליפה, כפילויות, סינון, ציון, מסמכים
    notify.py        סיכום יומי (אפליקציה / מייל / טלגרם)
  scheduler.py       תזמון סריקות וסיכום
frontend/            Next.js + Tailwind, ממשק בעברית
```

## API עיקרי

| | |
|---|---|
| `POST /api/profile/upload` | העלאת קו"ח וחילוץ |
| `GET/PUT /api/profile` | קריאה ועדכון פרופיל |
| `POST /api/profile/translate` | תרגום פרופיל |
| `POST /api/jobs` | שמירת משרה (תיאור מודבק) |
| `POST /api/jobs/{id}/match` | ציון התאמה |
| `POST /api/jobs/{id}/resume` | קו"ח מותאם |
| `POST /api/jobs/{id}/cover-letter` | מכתב מקדים (`tone`, `language`) |
| `GET /api/documents/{id}/export?format=pdf\|docx\|html` | ייצוא |
| `GET/PUT /api/preferences` | העדפות חיפוש |
| `GET/POST /api/sources`, `POST /api/sources/{id}/test` | מקורות משרות |
| `POST /api/scan`, `GET /api/scan/runs` | סריקה ידנית והיסטוריה |
| `GET /api/board?status=new` | לוח משרות ממוין |
| `PATCH /api/jobs/{id}/status` | מעניין / לא מתאים |
| `POST /api/digest`, `GET /api/notifications` | סיכום יומי |

תיעוד מלא: http://localhost:8000/docs

## השלבים הבאים
שלב 3: תור אישור, הגשה בלחיצה (Playwright) ולוח הגשות.
