import os
import re
import json
import time
import email
import imaplib
import html as htmllib
from email.header import decode_header, make_header
from email.utils import parseaddr

from flask import Flask, request, Response

app = Flask(__name__)

# ---------------------------------------------------------------
# הגדרות חשבונות: נשמרות ב-Render, במשתנה בשם ACCOUNTS (לא בקוד!)
# ---------------------------------------------------------------


def load_accounts():
    try:
        return json.loads(os.environ.get("ACCOUNTS", "[]"))
    except Exception as e:
        print("ACCOUNTS לא תקין:", e, flush=True)
        return []


def norm_phone(p):
    d = re.sub(r"\D", "", p or "")
    if d.startswith("972"):
        d = "0" + d[3:]
    return d


def find_account(phone):
    p = norm_phone(phone)
    if not p:
        return None
    for acc in load_accounts():
        if p in [norm_phone(x) for x in acc.get("phones", [])]:
            return acc
    return None


# הגנה מפני ניחוש קוד: 5 טעויות = חסימה ל-15 דקות
FAILS = {}


def is_locked(phone):
    n, t = FAILS.get(phone, (0, 0))
    if n >= 5 and time.time() - t < 900:
        return True
    if n >= 5:
        FAILS.pop(phone, None)
    return False


def add_fail(phone):
    n, _ = FAILS.get(phone, (0, 0))
    FAILS[phone] = (n + 1, time.time())


# ---------------------------------------------------------------
# עזרים לפקודות של ימות המשיח
# ---------------------------------------------------------------


def clean(text, limit=600):
    """משאיר רק אותיות, ספרות ורווחים. נקודה ופסיק שוברים פקודות בימות."""
    text = re.sub(r"[^\w\s]|_", " ", text or "")
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def reply(cmd):
    return Response(cmd, mimetype="text/plain; charset=utf-8")


def segs(parts, limit=600):
    """כל חלק הוא קטע הקראה נפרד (t-...), ובין הקטעים יש הפסקה קצרה."""
    if isinstance(parts, str):
        parts = [parts]
    out = [clean(p, limit) for p in parts]
    return ".".join("t-" + p for p in out if p)


def say(parts, limit=600):
    return "id_list_message=" + segs(parts, limit)


def ask(parts, name, max_digits, min_digits=1, limit=900):
    # הסוג No = בלי הקראה חוזרת ובלי בקשת אישור
    return "read=%s=%s,no,%d,%d,10,No,no,no" % (
        segs(parts, limit), name, max_digits, min_digits)


def bye(parts, limit=600):
    return say(parts, limit) + "&go_to_folder=hangup"


# ---------------------------------------------------------------
# קריאת מיילים (קריאה בלבד: לא מסמן כנקרא ולא משנה כלום)
# ---------------------------------------------------------------


def hdr(v):
    try:
        return str(make_header(decode_header(v or "")))
    except Exception:
        return v or ""


def sender_name(msg):
    name, addr = parseaddr(hdr(msg.get("From")))
    return name or addr


def body_text(msg):
    html_part = None
    for part in msg.walk():
        if part.get_content_disposition() == "attachment":
            continue
        ctype = part.get_content_type()
        if ctype not in ("text/plain", "text/html"):
            continue
        payload = part.get_payload(decode=True) or b""
        text = payload.decode(part.get_content_charset() or "utf-8",
                              errors="replace")
        if ctype == "text/plain":
            return text
        html_part = html_part or text
    html_part = re.sub(r"(?is)<(style|script).*?</\1>", " ", html_part or "")
    return htmllib.unescape(re.sub(r"<[^>]+>", " ", html_part))


def fetch_unread(acc, limit=5):
    box = imaplib.IMAP4_SSL("imap.gmail.com")
    try:
        box.login(acc["email"], acc["app_password"].replace(" ", ""))
        box.select("INBOX", readonly=True)
        _, data = box.uid("search", None, "UNSEEN")
        uids = data[0].split()[-limit:][::-1]  # החדשים ראשונים
        out = []
        for uid in uids:
            _, md = box.uid("fetch", uid, "(BODY.PEEK[])")
            msg = email.message_from_bytes(md[0][1])
            out.append({
                "from": sender_name(msg),
                "subject": hdr(msg.get("Subject")),
                "body": body_text(msg),
            })
        return out
    finally:
        try:
            box.logout()
        except Exception:
            pass


# ---------------------------------------------------------------
# נקודות הכניסה
# ---------------------------------------------------------------


@app.route("/")
def home():
    return "השרת פעיל"


@app.route("/yemot", methods=["GET", "POST"])
def yemot():
    p = request.values
    phone = norm_phone(p.get("ApiPhone", ""))
    # ללוג: רק סוף המספר ושמות הפרמטרים (בלי קודים)
    print("שיחה מ-***%s, פרמטרים: %s" % (phone[-3:], sorted(p.keys())),
          flush=True)

    acc = find_account(phone)
    if not acc or is_locked(phone):
        return reply(bye("מספר הטלפון אינו מורשה"))

    # שלב 1: קוד גישה
    pin = p.get("pin")
    if pin is None:
        return reply(ask("אנא הקישו את קוד הגישה", "pin", 8, 4))
    if pin != str(acc.get("pin")):
        add_fail(phone)
        return reply(bye("הקוד שגוי"))
    FAILS.pop(phone, None)

    # שלב 2: תפריט
    menu = p.get("menu")
    if menu is None:
        return reply(ask("לשמיעת המיילים החדשים הקישו 1. לסיום הקישו 9",
                         "menu", 1))
    if menu == "9":
        return reply(bye("להתראות"))
    if menu != "1":
        return reply(bye("בחירה לא תקינה"))

    # שלב 3: רשימת מיילים, ובחירת מייל להקראה
    try:
        mails = fetch_unread(acc)
    except Exception as e:
        print("שגיאת IMAP:", type(e).__name__, e, flush=True)
        return reply(bye("אירעה שגיאה בחיבור לחשבון המייל"))

    if not mails:
        return reply(bye("אין מיילים חדשים"))

    choice = p.get("mail")
    if choice is None:
        lines = ["יש %d מיילים חדשים" % len(mails)]
        for i, m in enumerate(mails, 1):
            lines.append("מייל %d מאת %s נושא %s" % (
                i, clean(m["from"], 40), clean(m["subject"], 60)))
        lines.append("להקראת מייל הקישו את מספרו")
        return reply(ask(lines, "mail", 1))

    if not choice.isdigit() or not (1 <= int(choice) <= len(mails)):
        return reply(bye("בחירה לא תקינה"))

    m = mails[int(choice) - 1]
    return reply(bye([
        "מאת " + clean(m["from"], 40),
        "נושא " + clean(m["subject"], 80),
        clean(m["body"], 800),
    ], limit=1000))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=10000)
