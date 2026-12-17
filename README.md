# Job Agent

אייג'נט אישי לחיפוש עבודה: מוצא משרות, נותן ציון התאמה, ומכין קו"ח ומכתב מקדים מותאמים לכל משרה. שום דבר לא נשלח בלי אישור ידני.

**מצב נוכחי: שלב 1, פרופיל ומסמכים.**

## מה עובד בשלב 1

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

ברירת המחדל היא SQLite בקובץ `backend/data/`. ל-PostgreSQL: `docker compose up -d` ולהגדיר `DATABASE_URL` ב-`.env`.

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

תיעוד מלא: http://localhost:8000/docs

## השלבים הבאים
שלב 2: העדפות חיפוש, מחברים ל-Comeet / Greenhouse / Lever, סריקה מתוזמנת ולוח משרות לפי ציון.
