from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from deep_translator import GoogleTranslator
from datetime import datetime
import os
import pickle
import uuid
import requests  # Weather
import numpy as np
from PIL import Image

# Try to import TF once at startup; handle environments where TF isn't installed
try:
    import tensorflow as tf
except Exception:
    tf = None

app = Flask(__name__)
app.secret_key = os.urandom(24)

# ==============================
# Weather Helper
# ==============================
WEATHER_API_KEY = "b2458feb297fa5c24753dd5b05b02d10"  # <-- your key
WEATHER_URL = "https://api.openweathermap.org/data/2.5/weather"

def get_weather(city):
    """
    Return (weather_dict, offline_flag).
    - weather_dict keys: city, temp, humidity, condition, wind_speed
    - offline_flag True => returned cached session data (API failed)
    """
    try:
        if not city:
            return None, True
        params = {"q": city, "appid": WEATHER_API_KEY, "units": "metric"}
        response = requests.get(WEATHER_URL, params=params, timeout=8)
        data = response.json()
        if data.get("cod") != 200:
            cached = session.get("last_weather")
            if cached:
                return cached, True
            return None, True

        weather_data = {
            "city": data.get("name", city),
            "temp": data["main"]["temp"],
            "humidity": data["main"]["humidity"],
            "condition": data["weather"][0]["description"],
            "wind_speed": data.get("wind", {}).get("speed", 0.0),
        }
        session["last_weather"] = weather_data
        return weather_data, False
    except Exception as e:
        print("Weather API error:", e)
        cached = session.get("last_weather")
        if cached:
            return cached, True
        return None, True


def weather_advice(crop, weather):
    if not weather:
        return t("Weather data not available.")
    temp = float(weather.get("temp", 0))
    hum = float(weather.get("humidity", 0))
    crop_l = (crop or "").lower()
    if "tomato" in crop_l:
        if temp > 30:
            return t("High temperature — water early morning/evening; use mulch; consider shade net mid-day.")
        elif temp < 15:
            return t("Cold spell — protect tomatoes with row cover/greenhouse; avoid late evening irrigation.")
        else:
            return t("Conditions are fine for tomatoes; keep leaves dry to reduce blight risk.")
    if "rice" in crop_l:
        if hum < 60:
            return t("Low humidity — ensure adequate irrigation; check bunds to retain water.")
        else:
            return t("Favorable for rice; monitor for blast after continuous humidity.")
    return t("General tip: keep soil moisture steady, avoid leaf wetness at night, and scout for pests after rain.")

# ==============================
# Translator Setup
# ==============================
# Supported languages (keeps the same list you had)
SUPPORTED_LANGUAGES = {
    'en': 'English', 'hi': 'हिन्दी', 'bn': 'বাংলা', 'ta': 'தமிழ்', 'te': 'తెలుగు',
    'kn': 'ಕನ್ನಡ', 'ml': 'മലയാളം', 'gu': 'ગુજરાતી', 'mr': 'मराठी', 'pa': 'ਪੰਜਾਬੀ',
    'or': 'ଓଡ଼ିଆ', 'as': 'অসমীয়া', 'ur': 'اردو'
}

# Simple in-memory cache for translations (process-lifetime)
translation_cache = {}

def _translate_text(text: str, target_lang: str) -> str:
    """Translate text -> target_lang using deep-translator. Returns original on failure."""
    if not text:
        return ""
    try:
        # use cache
        key = f"{target_lang}:{text}"
        if key in translation_cache:
            return translation_cache[key]
        translated = GoogleTranslator(source='auto', target=target_lang).translate(text)
        translation_cache[key] = translated
        return translated
    except Exception as e:
        print("Translation (deep-translator) error:", e)
        return text

def t(text: str) -> str:
    """
    Template translator function. Uses session['lang'] (defaults to 'en').
    Use in templates: {{ t('some text') }} and for flash messages: flash(t("..."))
    """
    lang = session.get('lang', 'en')
    if not text:
        return ""
    if lang == 'en':
        return text
    return _translate_text(text, lang)

# Helpers for API-level translations (explicit source/target)
def translate_to_en(text: str, src_lang: str) -> str:
    if not text:
        return ""
    if src_lang == 'en':
        return text
    try:
        return GoogleTranslator(source=src_lang, target='en').translate(text)
    except Exception as e:
        print("translate_to_en error:", e)
        return text

def translate_from_en(text: str, dest_lang: str) -> str:
    if not text:
        return ""
    if dest_lang == 'en':
        return text
    try:
        return GoogleTranslator(source='auto', target=dest_lang).translate(text)
    except Exception as e:
        print("translate_from_en error:", e)
        return text

@app.context_processor
def inject_translator():
    # makes t and SUPPORTED_LANGUAGES available to Jinja templates
    return dict(t=t, SUPPORTED_LANGUAGES=SUPPORTED_LANGUAGES)

# ==============================
# DB setup
# ==============================
instance_folder = os.path.join(app.root_path, 'instance')
static_upload_folder = os.path.join(app.root_path, 'static', 'uploads')
os.makedirs(instance_folder, exist_ok=True)
os.makedirs(static_upload_folder, exist_ok=True)

db_path = os.path.join(instance_folder, 'database.db')
app.config['SQLALCHEMY_DATABASE_URI'] = f'sqlite:///{db_path}'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['UPLOAD_FOLDER'] = static_upload_folder
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif'}

db = SQLAlchemy(app)

# ==============================
# Models
# ==============================
class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    role = db.Column(db.String(20), nullable=False)  # 'user' or 'admin'
    name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(100), unique=True, nullable=False)
    password = db.Column(db.String(200), nullable=False)

class Contact(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(100), nullable=False)
    message = db.Column(db.Text, nullable=False)

class CropIssue(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    crop_type = db.Column(db.String(100), nullable=False)
    description = db.Column(db.Text, nullable=False)
    image_filename = db.Column(db.String(200))
    user_id = db.Column(db.Integer, nullable=True)
    disease_name = db.Column(db.String(150), nullable=True)
    cure = db.Column(db.Text, nullable=True)

# ✅ Community Chat models
class CommunityPost(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, nullable=False)
    content = db.Column(db.Text, nullable=False)
    timestamp = db.Column(db.DateTime, default=db.func.current_timestamp())

class CommunityReply(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    post_id = db.Column(db.Integer, db.ForeignKey('community_post.id'), nullable=False)
    user_id = db.Column(db.Integer, nullable=False)
    content = db.Column(db.Text, nullable=False)
    timestamp = db.Column(db.DateTime, default=db.func.current_timestamp())

# ✅ Marketplace models
class Product(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(120), nullable=False)
    description = db.Column(db.Text, nullable=False)
    price = db.Column(db.Float, nullable=False)
    city = db.Column(db.String(80), nullable=False)
    image_filename = db.Column(db.String(200))
    user_id = db.Column(db.Integer, nullable=False)  # seller id
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
# ==============================
# Vendor Models
# ==============================
class VendorProduct(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(150), nullable=False)
    description = db.Column(db.Text, nullable=False)
    price = db.Column(db.Float, nullable=False)
    category = db.Column(db.String(80), nullable=False)  # Equipment, Fertilizer, Vehicle, etc.
    image_filename = db.Column(db.String(200))
    vendor_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class Message(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(db.Integer, db.ForeignKey('product.id'), nullable=False)
    sender_id = db.Column(db.Integer, nullable=False)
    receiver_id = db.Column(db.Integer, nullable=False)
    body = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)

# ==============================
# Utils
# ==============================
def allowed_file(filename):
    return bool(filename) and '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def is_admin():
    return session.get('user_role') == 'admin'

def unique_filename(original_name: str) -> str:
    ext = ''
    if '.' in original_name:
        ext = '.' + original_name.rsplit('.', 1)[1].lower()
    return f"{uuid.uuid4().hex}{ext}"

# ==============================
# AI Model Load
# ==============================
MODEL_PATH = "crop_disease_model.h5"
CLASS_MAP_PATH = "class_indices.pkl"
IMG_SIZE = 224

_ai_ready = False
_ai_error = None
_model = None
_labels_index_to_name = None

def _load_ai_assets():
    global _ai_ready, _ai_error, _model, _labels_index_to_name
    try:
        if tf is None:
            _ai_ready = False
            _ai_error = "TensorFlow not available."
            return
        if not os.path.exists(MODEL_PATH) or not os.path.exists(CLASS_MAP_PATH):
            _ai_ready = False
            _ai_error = "Model files not found."
            return
        _model = tf.keras.models.load_model(MODEL_PATH)
        class_indices = pickle.load(open(CLASS_MAP_PATH, "rb"))
        _labels_index_to_name = {v: k for k, v in class_indices.items()}
        _ai_ready = True
        _ai_error = None
        print("✅ AI model loaded.")
    except Exception as e:
        _ai_ready = False
        _ai_error = f"Failed to load AI model: {e}"
        print("❌", _ai_error)

_load_ai_assets()

CURE_MAP = {
    "Tomato___Early_blight": "Remove infected leaves; apply chlorothalonil or copper-based fungicide; rotate crops; avoid overhead irrigation.",
    "Tomato___Late_blight": "Use fungicides like metalaxyl or copper; remove infected plants; ensure airflow; avoid water on leaves.",
    "Tomato___healthy": "No disease detected. Maintain balanced watering, sunlight, and soil nutrition.",
}

def predict_disease(image_path: str):
    if not _ai_ready:
        return ("Unknown", f"AI not available: {_ai_error or 'Model not loaded.'}")
    try:
        with Image.open(image_path) as im:
            im = im.convert("RGB")
            im = im.resize((IMG_SIZE, IMG_SIZE))
            arr = np.asarray(im, dtype=np.float32) / 255.0
        arr = np.expand_dims(arr, axis=0)
        preds = _model.predict(arr)
        idx = int(np.argmax(preds, axis=1)[0])
        label = _labels_index_to_name.get(idx, "Unknown")
        cure = CURE_MAP.get(label, "General care advice.")
        return (label, cure)
    except Exception as e:
        return ("Unknown", f"Could not run prediction: {e}")

# ==============================
# Routes: Language
# ==============================
@app.route('/change-lang/<lang_code>')
def change_lang(lang_code):
    if lang_code in SUPPORTED_LANGUAGES:
        session['lang'] = lang_code
    # redirect back or to home
    return redirect(request.referrer or url_for('home'))

# ==============================
# Routes: Core Pages
# ==============================
@app.route('/')
def home():
    return render_template('index.html')

@app.route('/about')
def about():
    return render_template('about.html')

@app.route('/contact', methods=['GET', 'POST'])
def contact():
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        email = request.form.get('email', '').strip()
        message = request.form.get('message', '').strip()
        if not name or not email or not message:
            flash(t("Please fill all contact fields."))
            return redirect(url_for('contact'))
        new_contact = Contact(name=name, email=email, message=message)
        db.session.add(new_contact)
        db.session.commit()
        flash(t("Thanks for contacting us!"))
        return redirect(url_for('contact'))
    return render_template('contact.html')

# ==============================
# Routes: Crop Doctor
# ==============================
@app.route('/crop-doctor', methods=['GET', 'POST'])
def crop_doctor():
    if 'user_id' not in session:
        flash(t("You must log in to use the Crop AI Doctor."))
        return redirect(url_for('login'))

    if request.method == 'POST':
        crop_type = request.form.get('crop_type', '').strip()
        description = request.form.get('description', '').strip()
        file = request.files.get('image')
        city = request.form.get('city', '').strip()

        if not crop_type or not description:
            flash(t("Please fill crop type and description."))
            return redirect(url_for('crop_doctor'))

        filename, disease_name, cure = None, None, None
        if file and file.filename:
            if not allowed_file(file.filename):
                flash(t("Invalid file type."))
                return redirect(url_for('crop_doctor'))
            filename = unique_filename(file.filename)
            filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
            file.save(filepath)
            disease_name, cure = predict_disease(filepath)
        else:
            disease_name, cure = "Unknown", t("Please upload image or describe symptoms.")

        issue = CropIssue(
            crop_type=crop_type,
            description=description,
            image_filename=filename,
            user_id=session['user_id'],
            disease_name=disease_name,
            cure=cure
        )
        db.session.add(issue)
        db.session.commit()

        if city:
            session['city'] = city

        # Use t() to ensure flash message will be translated in templates
        flash(t(f"Disease: {disease_name} | Cure: {cure}"))
        return redirect(url_for('crop_doctor'))

    last_issue = CropIssue.query.filter_by(user_id=session['user_id']).order_by(CropIssue.id.desc()).first()
    city = request.args.get('city') or session.get('city') or 'Nashik'
    session['city'] = city
    w, offline = get_weather(city)
    weather = None
    if last_issue and w:
        weather = {
            "city": w["city"],
            "temp": w["temp"],
            "condition": w["condition"],
            "humidity": w["humidity"],
            "wind_speed": w["wind_speed"],
            "advice": weather_advice(last_issue.crop_type, w),
            "offline": offline
        }
    return render_template('crop_doctor.html',
                           last_issue=last_issue,
                           ai_ready=_ai_ready, ai_error=_ai_error,
                           weather=weather, city=city)

@app.route('/crop-issues')
def crop_issues():
    issues = CropIssue.query.order_by(CropIssue.id.desc()).all()
    return render_template('crop_issues.html', issues=issues)

# ==============================
# Routes: Community
# ==============================
@app.route('/community', methods=['GET', 'POST'])
def community():
    if 'user_id' not in session:
        flash(t("You must log in to join the community."))
        return redirect(url_for('login'))
    if request.method == 'POST':
        content = request.form.get('content', '').strip()
        if content:
            post = CommunityPost(user_id=session['user_id'], content=content)
            db.session.add(post)
            db.session.commit()
            flash(t("Your post has been shared!"))
        return redirect(url_for('community'))
    posts = CommunityPost.query.order_by(CommunityPost.timestamp.desc()).all()
    replies = {p.id: CommunityReply.query.filter_by(post_id=p.id).all() for p in posts}
    return render_template('community.html', posts=posts, replies=replies)

@app.route('/reply/<int:post_id>', methods=['POST'])
def reply(post_id):
    if 'user_id' not in session:
        flash(t("You must log in to reply."))
        return redirect(url_for('login'))
    content = request.form.get('content', '').strip()
    if content:
        rep = CommunityReply(post_id=post_id, user_id=session['user_id'], content=content)
        db.session.add(rep)
        db.session.commit()
        flash(t("Reply added."))
    return redirect(url_for('community'))

# ==============================
# Routes: Marketplace (list/search/add/detail) + Chat
# ==============================
@app.route('/marketplace')
def marketplace():
    q = request.args.get('q', '').strip()
    city = request.args.get('city', '').strip()

    query = Product.query.order_by(Product.created_at.desc())
    if q:
        like = f"%{q}%"
        query = query.filter(
            db.or_(Product.title.ilike(like), Product.description.ilike(like))
        )
    if city:
        query = query.filter(Product.city.ilike(f"%{city}%"))

    products = query.all()
    return render_template('marketplace.html', products=products, q=q, city=city)

@app.route('/marketplace/new', methods=['GET', 'POST'])
def marketplace_new():
    if 'user_id' not in session:
        flash(t("Please log in to add a product."))
        return redirect(url_for('login'))

    if request.method == 'POST':
        title = request.form.get('title', '').strip()
        description = request.form.get('description', '').strip()
        price = request.form.get('price', '0').strip()
        city = request.form.get('city', '').strip()
        file = request.files.get('image')

        if not title or not description or not city:
            flash(t("Please fill all required fields."))
            return redirect(url_for('marketplace_new'))

        image_filename = None
        if file and file.filename:
            if not allowed_file(file.filename):
                flash(t("Invalid file type. Upload png/jpg/jpeg/gif only."))
                return redirect(url_for('marketplace_new'))
            image_filename = unique_filename(file.filename)
            file.save(os.path.join(app.config['UPLOAD_FOLDER'], image_filename))

        try:
            price_val = float(price)
        except Exception:
            price_val = 0.0

        p = Product(
            title=title,
            description=description,
            price=price_val,
            city=city,
            image_filename=image_filename,
            user_id=session['user_id']
        )
        db.session.add(p)
        db.session.commit()
        flash(t("Product listed successfully!"))
        return redirect(url_for('marketplace'))

    return render_template('product_form.html')

@app.route('/marketplace/<int:product_id>')
def product_detail(product_id):
    product = Product.query.get_or_404(product_id)
    return render_template('product_detail.html', product=product)

@app.route('/chat/<int:product_id>/<int:other_user_id>', methods=['GET', 'POST'])
def chat(product_id, other_user_id):
    if 'user_id' not in session:
        flash(t("Please log in to chat."))
        return redirect(url_for('login'))

    me = session['user_id']
    product = Product.query.get_or_404(product_id)

    if request.method == 'POST':
        body = request.form.get('body', '').strip()
        if body:
            msg = Message(
                product_id=product_id,
                sender_id=me,
                receiver_id=other_user_id,
                body=body
            )
            db.session.add(msg)
            db.session.commit()
        return redirect(url_for('chat', product_id=product_id, other_user_id=other_user_id))

    thread = Message.query.filter(
        Message.product_id == product_id,
        db.or_(
            db.and_(Message.sender_id == me, Message.receiver_id == other_user_id),
            db.and_(Message.sender_id == other_user_id, Message.receiver_id == me),
        )
    ).order_by(Message.created_at.asc()).all()

    me_name = session.get('user_name', 'Me')
    other = User.query.get(other_user_id)
    other_name = other.name if other else f"User {other_user_id}"

    return render_template('chat.html',
                           product=product, thread=thread,
                           me_id=me, me_name=me_name, other_name=other_name,
                           other_user_id=other_user_id)

# ==============================
# Routes: Voice Assistant (page + API)
# ==============================
@app.route('/voice-assistant')
def voice_assistant():
    return render_template('voice_assistant.html')

def _simple_crop_qa(question_en: str) -> str:
    """Very small rule-based brain now; replace with your AI later."""
    q = (question_en or "").lower()

    if "yellow" in q and ("leaf" in q or "leaves" in q):
        return ("Yellowing leaves often indicate nitrogen deficiency or over-watering. "
                "Try light urea top-dressing and ensure good drainage. Check for pests under leaves.")

    if "tomato" in q and ("spot" in q or "blight" in q):
        return ("Likely early/septoria blight. Remove infected leaves, avoid overhead watering, "
                "improve airflow, and consider a copper/chlorothalonil fungicide as per label.")

    if "irrigation" in q or "watering" in q:
        return ("Prefer deep, infrequent irrigation early morning. Keep foliage dry at night; "
                "use mulch to retain moisture and reduce disease risk.")

    if "fertilizer" in q or "npk" in q or "manure" in q:
        return ("General guide: Basal NPK 10:26:26 at planting for many crops, then split urea doses. "
                "Add compost for soil health. Do a soil test for exact recommendations.")

    if "weather" in q or "rain" in q or "temperature" in q:
        city = session.get('city', 'Nashik')
        w, offline = get_weather(city)
        if w:
            return (f"Weather in {w['city']}: {w['temp']}°C, {w['humidity']}% humidity, "
                    f"{w['condition']}. {'(showing last saved result)' if offline else ''}")
        else:
            return "I couldn’t fetch weather now. Try again or set your city on the Crop Doctor page."

    return ("Thanks! I didn’t fully catch the specifics. "
            "Tell me crop name + symptom (e.g., 'Tomato leaves with brown spots').")

@app.route('/api/ask', methods=['POST'])
def api_ask():
    """
    JSON in: { "text": "...", "lang": "hi" }  (lang optional; default 'en')
    JSON out: { "answer": "...", "lang": "<same as input>" }
    """
    try:
        data = request.get_json(force=True, silent=True) or {}
        user_text = (data.get('text') or "").strip()
        lang = (data.get('lang') or "en").lower()

        if not user_text:
            return jsonify({"answer": t("Please say or type your question."), "lang": lang}), 200

        # 1) translate to English if needed (best-effort)
        try:
            text_en = translate_to_en(user_text, lang) if lang != 'en' else user_text
        except Exception as e:
            print("Translate->EN error:", e)
            text_en = user_text  # fallback

        # 2) get answer (rule-based)
        answer_en = _simple_crop_qa(text_en)

        # 3) translate back to user's language (best-effort)
        try:
            answer_out = translate_from_en(answer_en, lang) if lang != 'en' else answer_en
        except Exception as e:
            print("Translate EN->OUT error:", e)
            answer_out = answer_en

        return jsonify({"answer": answer_out, "lang": lang}), 200

    except Exception as e:
        print("api_ask error:", e)
        return jsonify({"answer": t("Sorry, something went wrong on the server.")}), 500

@app.route("/conversations")
def conversations():
    if "user_id" not in session:
        flash(t("Please log in first."))
        return redirect(url_for("login"))

    me = session["user_id"]

    # NOTE: your SQL here referenced tables names 'chat'/'product'/'user' lowercase - make sure your DB has that schema.
    # If your actual table names are different adapt the raw SQL or use SQLAlchemy queries.
    try:
        results = db.session.execute("""
            SELECT c.product_id, 
                   p.title as product_title,
                   CASE WHEN c.sender_id = :me THEN u2.name ELSE u1.name END as other_name,
                   CASE WHEN c.sender_id = :me THEN c.receiver_id ELSE c.sender_id END as other_user_id,
                   c.body as last_message,
                   c.created_at as last_time
            FROM chat c
            JOIN product p ON p.id = c.product_id
            JOIN \"user\" u1 ON u1.id = c.sender_id
            JOIN \"user\" u2 ON u2.id = c.receiver_id
            WHERE c.sender_id = :me OR c.receiver_id = :me
            ORDER BY c.created_at DESC
        """, {"me": me}).fetchall()
    except Exception as e:
        print("conversations raw SQL error:", e)
        results = []

    return render_template("conversations.html", conversations=results)


# ==============================
# Routes: Misc Pages
# ==============================
@app.route('/packages')
def packages():
    return render_template('packages.html')

@app.route('/support')
def support():
    return render_template('support.html')

@app.route('/weather')
def weather():
    return render_template('weather.html')

# ==============================
# Auth & Admin
# ==============================
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email = request.form.get('email', '').strip()
        password_input = request.form.get('password', '')
        user = User.query.filter_by(email=email).first()
        if user and check_password_hash(user.password, password_input):
            session['user_id'] = user.id
            session['user_role'] = user.role
            session['user_name'] = user.name
            flash(t("Login successful!"))
            return redirect(url_for('home'))
        else:
            flash(t("Invalid email or password."))
            return redirect(url_for('login'))
    return render_template('login.html')

@app.route('/admin-login', methods=['GET', 'POST'])
def admin_login():
    if request.method == 'POST':
        email = request.form.get('email', '').strip()
        password_input = request.form.get('password', '')
        admin = User.query.filter_by(email=email, role='admin').first()
        if admin and check_password_hash(admin.password, password_input):
            session['user_id'] = admin.id
            session['user_role'] = admin.role
            session['user_name'] = admin.name
            flash(t("Admin login successful."))
            return redirect(url_for('admin_dashboard'))
        else:
            flash(t("Invalid admin credentials."))
            return redirect(url_for('admin_login'))
    return render_template('admin_login.html')

@app.route('/admin-dashboard')
def admin_dashboard():
    if not is_admin():
        flash(t("Unauthorized access."))
        return redirect(url_for('home'))
    users = User.query.all()
    issues = CropIssue.query.order_by(CropIssue.id.desc()).all()
    contacts = Contact.query.order_by(Contact.id.desc()).all()
    return render_template('admin_dashboard.html',
                           users=users, issues=issues, contacts=contacts,
                           ai_ready=_ai_ready, ai_error=_ai_error)

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        role = request.form.get('role', 'user')
        name = request.form.get('name', '').strip()
        email = request.form.get('email', '').strip()
        raw_password = request.form.get('password', '')
        if not name or not email or not raw_password:
            flash(t("Please fill all required fields."))
            return redirect(url_for('register'))
        if User.query.filter_by(email=email).first():
            flash(t("Email already registered."))
            return redirect(url_for('register'))
        password = generate_password_hash(raw_password)
        new_user = User(role=role, name=name, email=email, password=password)
        db.session.add(new_user)
        db.session.commit()
        flash(t("Registered successfully! You can now login."))
        return redirect(url_for('login'))
    return render_template('registration.html')

@app.route('/logout')
def logout():
    session.clear()
    flash(t("Logged out successfully."))
    return redirect(url_for('home'))
# ==============================
# Vendor Routes
# ==============================
@app.route('/vendor-dashboard')
def vendor_dashboard():
    if session.get('user_role') != 'vendor':
        flash(t("Unauthorized. Vendors only."))
        return redirect(url_for('home'))
    products = VendorProduct.query.filter_by(vendor_id=session['user_id']).all()
    return render_template('vendor_dashboard.html', products=products)

@app.route('/vendor/add', methods=['GET', 'POST'])
def vendor_add():
    if session.get('user_role') != 'vendor':
        flash(t("Unauthorized. Vendors only."))
        return redirect(url_for('home'))

    if request.method == 'POST':
        title = request.form['title'].strip()
        description = request.form['description'].strip()
        price = request.form['price']
        category = request.form['category']
        file = request.files.get('image')

        image_filename = None
        if file and allowed_file(file.filename):
            image_filename = unique_filename(file.filename)
            file.save(os.path.join(app.config['UPLOAD_FOLDER'], image_filename))

        product = VendorProduct(
            title=title, description=description, price=price,
            category=category, image_filename=image_filename,
            vendor_id=session['user_id']
        )
        db.session.add(product)
        db.session.commit()
        flash(t("Product added successfully!"))
        return redirect(url_for('vendor_dashboard'))

    return render_template('vendor_add.html')

@app.route('/vendor/products')
def vendor_products():
    # Public page - shows all vendor products (like mini Amazon for farmers)
    products = VendorProduct.query.order_by(VendorProduct.created_at.desc()).all()
    return render_template('vendor_products.html', products=products)


# ==============================
# Run the App
# ==============================
if __name__ == '__main__':
    with app.app_context():
        db.create_all()
        admin_email = 'admin@agroconnect.com'
        existing_admin = User.query.filter_by(email=admin_email).first()
        if not existing_admin:
            dummy_admin = User(role='admin', name='Admin User',
                               email=admin_email,
                               password=generate_password_hash('admin123'))
            db.session.add(dummy_admin)
            db.session.commit()
            print("✅ Admin user created.")
        if not _ai_ready:
            _load_ai_assets()
            if not _ai_ready:
                print("⚠️ AI not ready:", _ai_error)
    app.run(debug=True) 