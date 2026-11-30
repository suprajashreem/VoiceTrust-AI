import os, re, io, json, random
from datetime import datetime
import requests
from dotenv import load_dotenv
from flask import Flask, request, jsonify, session
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash

load_dotenv()
DATA = os.path.abspath(os.getenv("DATA_DIR", "data"))
os.makedirs(DATA, exist_ok=True)
app = Flask(__name__, static_folder="static", static_url_path="")
app.config.update(
    SECRET_KEY=os.getenv("SECRET_KEY", "dev-secret-change-me"),
    SQLALCHEMY_DATABASE_URI=os.getenv("DATABASE_URL", "sqlite:///" + DATA + "/voicetrust.db"),
    MAX_CONTENT_LENGTH=5 * 1024 * 1024,
    SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax")
db = SQLAlchemy(app)
LANG_NAMES = {"en": "English", "kn": "Kannada", "hi": "Hindi", "ta": "Tamil", "te": "Telugu",
              "ml": "Malayalam", "mr": "Marathi", "bn": "Bengali"}

class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(200), unique=True, nullable=False)
    name = db.Column(db.String(100))
    pw = db.Column(db.String(300), nullable=False)
    created = db.Column(db.DateTime, default=datetime.utcnow)

class Document(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    name = db.Column(db.String(300))
    mode = db.Column(db.String(20))  # "ai" or "rules"
    created = db.Column(db.DateTime, default=datetime.utcnow)
    clauses = db.relationship("Clause", backref="doc", cascade="all, delete-orphan", order_by="Clause.idx")
    messages = db.relationship("Message", cascade="all, delete-orphan")
    quizzes = db.relationship("QuizResult", cascade="all, delete-orphan")
    reviews = db.relationship("Review", cascade="all, delete-orphan")

class Clause(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    doc_id = db.Column(db.Integer, db.ForeignKey("document.id"), nullable=False)
    idx = db.Column(db.Integer)
    ref = db.Column(db.String(100))
    text = db.Column(db.Text)
    category = db.Column(db.String(30))
    label = db.Column(db.String(40))
    why = db.Column(db.Text)
    explanation = db.Column(db.Text)  # None unless AI generated
    figures = db.Column(db.Text, default="[]")

class Message(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    doc_id = db.Column(db.Integer, db.ForeignKey("document.id"), nullable=False)
    role = db.Column(db.String(10))
    text = db.Column(db.Text)
    created = db.Column(db.DateTime, default=datetime.utcnow)

class QuizResult(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    doc_id = db.Column(db.Integer, db.ForeignKey("document.id"), nullable=False)
    score = db.Column(db.Integer)
    total = db.Column(db.Integer)
    created = db.Column(db.DateTime, default=datetime.utcnow)

class Review(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    doc_id = db.Column(db.Integer, db.ForeignKey("document.id"), nullable=False)
    language = db.Column(db.String(10))
    created = db.Column(db.DateTime, default=datetime.utcnow)

with app.app_context():
    db.create_all()

CATS = {
    "interest": ("Interest rates", "Financial Risk", ["interest", "apr", "per annum", "p.a."],
                 "This sets how much extra you pay on the money you borrow."),
    "fees": ("Fees and charges", "Financial Risk", ["fee", "charge", "processing", "maintenance", "gst"],
             "Fees add to the real cost and may not be refundable."),
    "penalty": ("Late payment penalties", "Financial Risk", ["penalty", "penal", "late payment", "default", "overdue", "bounce"],
                "Missing a payment can cost you extra money or trigger stronger action."),
    "repayment": ("Repayment conditions", "Important", ["emi", "repay", "instalment", "installment", "prepay", "foreclos", "tenure"],
                  "This decides how and when you pay the bank back, including paying early."),
    "closure": ("Account closure", "Important", ["clos", "terminat", "cancel"],
                "This explains who can end the agreement and when."),
    "renewal": ("Automatic renewal", "Important", ["auto-renew", "automatic renewal", "renew"],
                "The agreement may continue without a fresh decision from you."),
    "privacy": ("Data privacy", "Important", ["personal information", "share", "privacy", "credit bureau", "data"],
                "This says who else can receive your personal information."),
    "obligation": ("Customer obligations", "Customer Responsibility", ["you shall", "you must", "you agree", "responsib", "undertake", "inform the bank"],
                   "These are things you are expected to do under the agreement."),
}
FIG = re.compile(r"(?:₹|Rs\.?|INR)\s?[\d,]+(?:\.\d+)?|\d+(?:\.\d+)?\s?%|\d+\s+(?:days?|months?|years?)", re.I)

def classify(text):
    t = text.lower()
    best, score = None, 0
    for k, (_, _, kws, _) in CATS.items():
        s = sum(t.count(w) for w in kws)
        if s > score:
            best, score = k, s
    return best

def extract(f):
    name = (f.filename or "").lower()
    data = f.read()
    if name.endswith(".pdf") and data[:4] == b"%PDF":
        import fitz
        pdf = fitz.open(stream=data, filetype="pdf")
        return [("Page %d" % (n + 1), p.get_text()) for n, p in enumerate(pdf)]
    if name.endswith(".docx") and data[:2] == b"PK":
        import docx
        d = docx.Document(io.BytesIO(data))
        return [("Document", "\n\n".join(p.text for p in d.paragraphs))]
    if name.endswith(".txt"):
        return [("Document", data.decode("utf-8", "ignore"))]
    raise ValueError("Only valid PDF, DOCX or TXT files up to 5 MB are allowed.")

def split_clauses(pages):
    out = []
    for label, text in pages:
        parts = re.split(r"\n\s*\n|\n(?=\s*\d+(?:\.\d+)*[\.\)]\s)", text)
        for k, p in enumerate(parts, 1):
            p = re.sub(r"\s+", " ", p).strip()
            if len(p) < 30:
                continue
            m = re.match(r"(\d+(?:\.\d+)*)[\.\)]", p)
            out.append((f"{label}, §{m.group(1)}" if m else f"{label}, para {k}", p))
    return out

def gemini(prompt, as_json=False):
    key = (os.getenv("GEMINI_API_KEY") or "").strip()
    if not key:
        return None
    body = {"contents": [{"parts": [{"text": prompt}]}]}
    if as_json:
        body["generationConfig"] = {"responseMimeType": "application/json"}
    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                      headers={"x-goog-api-key": key}, json=body, timeout=90)
    r.raise_for_status()
    txt = r.json()["candidates"][0]["content"]["parts"][0]["text"]
    return json.loads(txt) if as_json else txt

def ai_explain(clauses):
    for i in range(0, len(clauses), 12):
        chunk = clauses[i:i + 12]
        items = [{"i": c.id, "text": c.text[:1500]} for c in chunk]
        prompt = ("You explain banking agreements to ordinary customers in simple English. For each clause, use ONLY its text. "
                  "Never invent fees, rates or conditions. If something is unclear, say 'Unclear in the document.' "
                  "Return a JSON array of {\"i\": id, \"explanation\": \"1-2 simple sentences\", \"why\": \"why it matters to the customer\"}.\n"
                  + json.dumps(items))
        res = gemini(prompt, True)
        by = {c.id: c for c in chunk}
        for r in res:
            c = by.get(r.get("i"))
            if c:
                c.explanation = str(r.get("explanation", ""))[:1000]
                c.why = str(r.get("why", c.why or ""))[:600]

def build_doc(uid, name, pages, consent):
    d = Document(user_id=uid, name=name, mode="rules")
    db.session.add(d)
    for n, (ref, text) in enumerate(split_clauses(pages), 1):
        cat = classify(text)
        label, why = ("General Information", "No specific financial or risk term was detected by the keyword rules.")
        if cat:
            label, why = CATS[cat][1], CATS[cat][3]
        d.clauses.append(Clause(idx=n, ref=ref, text=text, category=cat or "general", label=label,
                                why=why, figures=json.dumps(FIG.findall(text))))
    if not d.clauses:
        raise ValueError("No readable text found in this document.")
    db.session.flush()
    if os.getenv("GEMINI_API_KEY") and consent:
        try:
            ai_explain(d.clauses)
            d.mode = "ai"
        except Exception as e:
            print("GEMINI ANALYSIS FAILED:", type(e).__name__, (getattr(getattr(e, "response", None), "text", "") or str(e))[:400])
            d.mode = "rules"
    db.session.commit()
    return d

def me():
    return session.get("uid")

def need_user():
    if not me():
        return jsonify(error="Please log in."), 401

def own(did):
    return Document.query.filter_by(id=did, user_id=me()).first()

def cdict(c):
    return dict(id=c.id, idx=c.idx, ref=c.ref, text=c.text, category=c.category, label=c.label, why=c.why,
                explanation=c.explanation, figures=json.loads(c.figures or "[]"),
                category_name=CATS[c.category][0] if c.category in CATS else "General")

@app.get("/")
def index():
    return app.send_static_file("index.html")

@app.get("/api/config")
def config():
    return jsonify(ai=bool(os.getenv("GEMINI_API_KEY")), languages=LANG_NAMES, user=me() and User.query.get(me()).name)

@app.post("/api/register")
def register():
    j = request.json or {}
    email, pw = (j.get("email") or "").strip().lower(), j.get("password") or ""
    if "@" not in email or len(pw) < 8:
        return jsonify(error="Enter a valid email and a password of at least 8 characters."), 400
    if User.query.filter_by(email=email).first():
        return jsonify(error="This email is already registered."), 400
    u = User(email=email, name=(j.get("name") or email.split("@")[0])[:100], pw=generate_password_hash(pw))
    db.session.add(u); db.session.commit()
    session["uid"] = u.id
    return jsonify(name=u.name)

@app.post("/api/login")
def login():
    j = request.json or {}
    u = User.query.filter_by(email=(j.get("email") or "").strip().lower()).first()
    if not u or not check_password_hash(u.pw, j.get("password") or ""):
        return jsonify(error="Email or password is incorrect."), 401
    session["uid"] = u.id
    return jsonify(name=u.name)

@app.post("/api/logout")
def logout():
    session.clear()
    return jsonify(ok=True)

@app.get("/api/documents")
def docs():
    if need_user(): return need_user()
    return jsonify([dict(id=d.id, name=d.name, mode=d.mode, created=d.created.isoformat(), clauses=len(d.clauses))
                    for d in Document.query.filter_by(user_id=me()).order_by(Document.id.desc())])

@app.post("/api/documents")
def upload():
    if need_user(): return need_user()
    f = request.files.get("file")
    if not f:
        return jsonify(error="Choose a file first."), 400
    try:
        d = build_doc(me(), f.filename[:300], extract(f), request.form.get("consent") == "true")
    except ValueError as e:
        return jsonify(error=str(e)), 400
    except Exception:
        return jsonify(error="Could not read this file."), 400
    return jsonify(id=d.id)

@app.post("/api/documents/sample")
def sample():
    if need_user(): return need_user()
    with open(os.path.join(os.path.dirname(__file__), "sample_agreement.txt"), encoding="utf-8") as fh:
        d = build_doc(me(), "Sample loan agreement (fictional)", [("Document", fh.read())], True)
    return jsonify(id=d.id)

@app.get("/api/documents/<int:did>")
def get_doc(did):
    if need_user(): return need_user()
    d = own(did)
    if not d: return jsonify(error="Document not found."), 404
    q = QuizResult.query.filter_by(doc_id=did).order_by(QuizResult.id.desc()).first()
    return jsonify(id=d.id, name=d.name, mode=d.mode, clauses=[cdict(c) for c in d.clauses],
                   questions=[m.text for m in d.messages if m.role == "user"],
                   quiz=q and dict(score=q.score, total=q.total), reviewed=bool(d.reviews))

@app.delete("/api/documents/<int:did>")
def del_doc(did):
    if need_user(): return need_user()
    d = own(did)
    if not d: return jsonify(error="Document not found."), 404
    db.session.delete(d); db.session.commit()
    return jsonify(ok=True)

STOP = set("what is the a an if i my me do does can will are any to of for in on it be there this that how when".split())
SYN = {"emi": "repay instalment", "miss": "late penalty overdue", "missed": "late penalty overdue", "close": "closure terminat cancel",
       "early": "prepay foreclos", "share": "share personal privacy", "information": "personal privacy", "penalties": "penalty",
       "fee": "fee charge processing", "fees": "fee charge processing", "annual": "maintenance"}

def retrieve(d, q, k=3):
    words = [w for w in re.findall(r"[a-z]+", q.lower()) if w not in STOP]
    words += [x for w in list(words) for x in SYN.get(w, "").split()]
    scored = []
    for c in d.clauses:
        t = c.text.lower()
        s = sum(1 for w in set(words) if w in t)
        if s: scored.append((s, c))
    scored.sort(key=lambda x: -x[0])
    return [c for _, c in scored[:k]]

@app.post("/api/documents/<int:did>/chat")
def chat(did):
    if need_user(): return need_user()
    d = own(did)
    if not d: return jsonify(error="Document not found."), 404
    j = request.json or {}
    q, lang = (j.get("question") or "").strip()[:500], j.get("language", "en")
    if not q: return jsonify(error="Type or speak a question."), 400
    hits = retrieve(d, q, 5 if os.getenv("GEMINI_API_KEY") else 2)
    refs = [dict(id=c.id, ref=c.ref) for c in hits]
    answer, source = None, "rules"
    if not hits:
        answer = "I could not find this in the uploaded document, so I cannot answer it. Please ask your bank."
    elif os.getenv("GEMINI_API_KEY") and j.get("consent", True):
        try:
            ctx = "\n".join(f"[{c.ref}] {c.text}" for c in hits)
            r = gemini(f"Answer the customer's question using ONLY these clauses. Cite clause refs in square brackets. "
                       f"If the clauses do not answer it, reply exactly NOT_FOUND. Reply in {LANG_NAMES.get(lang, 'English')}, "
                       f"keeping numbers, percentages and dates unchanged.\nClauses:\n{ctx}\nQuestion: {q}")
            if r.strip() == "NOT_FOUND":
                answer, refs = "I could not find this in the uploaded document, so I cannot answer it. Please ask your bank.", []
            else:
                answer, source = r.strip(), "ai"
        except Exception:
            answer = None
    if answer is None:
        answer = "Closest matching clauses from your document (original wording):\n\n" + "\n\n".join(f"[{c.ref}] {c.text}" for c in hits)
    db.session.add(Message(doc_id=did, role="user", text=q))
    db.session.add(Message(doc_id=did, role="bot", text=answer))
    db.session.commit()
    return jsonify(answer=answer, refs=refs, source=source)

@app.post("/api/documents/<int:did>/translate")
def translate(did):
    if need_user(): return need_user()
    d = own(did)
    if not d: return jsonify(error="Document not found."), 404
    lang = (request.json or {}).get("language", "en")
    if lang not in LANG_NAMES or lang == "en":
        return jsonify(items={})
    if not os.getenv("GEMINI_API_KEY") or d.mode != "ai":
        return jsonify(error="Translation needs a Gemini API key on the server. Showing English."), 503
    out = {}
    cl = [c for c in d.clauses if c.explanation]
    try:
        for i in range(0, len(cl), 12):
            chunk = cl[i:i + 12]
            items = [{"i": c.id, "explanation": c.explanation, "why": c.why} for c in chunk]
            res = gemini(f"Translate these banking explanations into {LANG_NAMES[lang]}. Keep all numbers, percentages, dates, "
                         f"currency amounts and legal meaning exactly. Return a JSON array of {{\"i\", \"explanation\", \"why\"}}.\n"
                         + json.dumps(items, ensure_ascii=False), True)
            src = {c.id: c for c in chunk}
            for r in res:
                c = src.get(r.get("i"))
                if not c: continue
                nums = re.findall(r"\d[\d,\.]*", (c.explanation or "") + (c.why or ""))
                tr = (r.get("explanation", "") + r.get("why", ""))
                out[c.id] = dict(explanation=r.get("explanation"), why=r.get("why"),
                                 verify=any(n.strip(".,") not in tr for n in nums))
    except Exception as e:
        print("GEMINI TRANSLATION FAILED:", type(e).__name__, (getattr(getattr(e, "response", None), "text", "") or str(e))[:400])
        return jsonify(error="Translation failed. Check the terminal for the reason."), 502
    return jsonify(items=out)

def alt(fig, seed):
    m = re.search(r"\d+(?:\.\d+)?", fig)
    n = float(m.group())
    rnd = random.Random(seed)
    vals = {round(n * f, 1 if "." in m.group() else 0) for f in (0.5, 0.8, 1.5, 2)}
    vals.discard(n)
    pick = rnd.sample(sorted(vals), 2)
    fmt = lambda v: str(int(v)) if v == int(v) else str(v)
    return [fig.replace(m.group(), fmt(v)) for v in pick]

@app.get("/api/documents/<int:did>/quiz")
def quiz(did):
    if need_user(): return need_user()
    d = own(did)
    if not d: return jsonify(error="Document not found."), 404
    allfigs = " ".join(c.text for c in d.clauses)
    qs = []
    for c in d.clauses:
        figs = json.loads(c.figures or "[]")
        if figs and c.category in CATS and len(qs) < 5:
            opts = [figs[0]] + [x for x in alt(figs[0], c.id) if x not in allfigs]
            if len(opts) < 3: continue
            random.Random(c.id).shuffle(opts)
            qs.append(dict(q=f"In the clause about “{CATS[c.category][0].lower()}” ({c.ref}), which figure appears?",
                           options=opts, answer=opts.index(figs[0]), ref=c.ref))
    return jsonify(questions=qs)

@app.post("/api/documents/<int:did>/quiz")
def quiz_save(did):
    if need_user(): return need_user()
    if not own(did): return jsonify(error="Document not found."), 404
    j = request.json or {}
    db.session.add(QuizResult(doc_id=did, score=int(j.get("score", 0)), total=int(j.get("total", 0))))
    db.session.commit()
    return jsonify(ok=True)

@app.post("/api/documents/<int:did>/review")
def review(did):
    if need_user(): return need_user()
    if not own(did): return jsonify(error="Document not found."), 404
    db.session.add(Review(doc_id=did, language=(request.json or {}).get("language", "en")))
    db.session.commit()
    return jsonify(ok=True)
