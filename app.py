"""Roomies demo backend with login, signup, and room search endpoints."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
import os
from dotenv import load_dotenv

load_dotenv()  # Load environment variables from .env file

from datetime import datetime, timedelta
from typing import Any, Dict, Optional, cast

from flask import (
    Flask,
    flash,
    has_request_context,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
    send_file,
)
import io
import pandas as pd
from flask_bcrypt import Bcrypt
from flask_cors import CORS
from flask_login import (
    LoginManager,
    UserMixin,
    current_user,
    login_required,
    login_user,
    logout_user,
)
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import event, func, inspect, or_, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from functools import wraps
from search_engine import SearchTrie
from agents.chatbot import chatbot
from utils.verification import process_verification  # Import verification logic
from utils.n8n_service import trigger_n8n_verification # Import n8n service
from services.news_service import NewsService

# Initialize News Service
news_service = NewsService()

# Import config
try:
    import config
except ImportError:
    config = None

# ---------------------------------------------------------------------------
# Flask application factory-style setup
# ---------------------------------------------------------------------------
app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", getattr(config, "SECRET_KEY", "roomies-dev-secret"))
app.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get(
    "DATABASE_URL", getattr(config, "DATABASE_URL", "sqlite:///roomies.db")
)
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

# Initialize Search Trie
search_trie = SearchTrie()

# Admin configuration
ADMIN_EMAIL = getattr(config, "ADMIN_EMAIL", "admin@roomies.in")
ADMIN_PASSWORD = getattr(config, "ADMIN_PASSWORD", "admin123")

CORS(app)
db = SQLAlchemy(app)
bcrypt = Bcrypt(app)
login_manager = LoginManager(app)
login_manager.login_view = "login"
login_manager.login_message_category = "warning"

@login_manager.user_loader
def load_user(user_id: str):
    """Load user by ID for Flask-Login."""
    if not user_id or ":" not in user_id:
        return None
    
    try:
        role, id_str = user_id.split(":", 1)
        uid = int(id_str)
        
        if role == "student":
            return Student.query.get(uid)
        elif role == "owner":
            return Owner.query.get(uid)
        elif role == "admin":
            return Admin.query.get(uid)
    except (ValueError, AttributeError):
        return None
    
    return None

# Configure Logging
if not app.debug:
    if not os.path.exists('logs'):
        os.mkdir('logs')
    file_handler = RotatingFileHandler('logs/roomies.log', maxBytes=10240, backupCount=10)
    file_handler.setFormatter(logging.Formatter(
        '%(asctime)s %(levelname)s: %(message)s [in %(pathname)s:%(lineno)d]'
    ))
    file_handler.setLevel(logging.INFO)
    app.logger.addHandler(file_handler)

    app.logger.setLevel(logging.INFO)
    app.logger.info('Roomies startup')

# Error Handlers
@app.errorhandler(404)
def not_found_error(error):
    return render_template('404.html'), 404

@app.errorhandler(500)
def internal_error(error):
    db.session.rollback()
    app.logger.error(f"Server Error: {error}")
    return render_template('500.html'), 500

if app.config["SQLALCHEMY_DATABASE_URI"].startswith("sqlite"):
    @event.listens_for(Engine, "connect")
    def set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated or getattr(current_user, 'role', '') != 'admin':
            flash("You need admin privileges to access this page.", "error")
            return redirect(url_for("admin_login"))
        return f(*args, **kwargs)
    return decorated_function

# Ensure upload directories exist for future use
for folder in ("uploads", "exports"):
    os.makedirs(os.path.join(app.root_path, folder), exist_ok=True)


# ---------------------------------------------------------------------------
# Model helpers
# ---------------------------------------------------------------------------
class TimestampMixin:
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )


class PasswordMixin:
    """Reusable password helpers for SQLAlchemy models."""

    password = db.Column(db.String(255), nullable=False)

    def set_password(self, raw_password: str) -> None:
        self.password = bcrypt.generate_password_hash(raw_password).decode("utf-8")

    def verify_password(self, raw_password: str) -> bool:
        if not self.password:
            return False
        try:
            return bcrypt.check_password_hash(self.password, raw_password)
        except ValueError:
            # Gracefully fall back for legacy plain-text rows
            return self.password == raw_password


# ---------------------------------------------------------------------------
# Database models
# ---------------------------------------------------------------------------
class Student(TimestampMixin, PasswordMixin, UserMixin, db.Model):
    __tablename__ = "students"

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False)
    name = db.Column(db.String(255), nullable=False)
    college = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(32), nullable=False, default="student")
    verified = db.Column(db.Boolean, default=False)
    budget = db.Column(db.Integer)
    lifestyle = db.Column(db.String(50))
    study_hours = db.Column(db.String(50))
    commute_pref = db.Column(db.String(50))

    def get_id(self) -> str:  # type: ignore[override]
        return f"student:{self.id}"


class Owner(TimestampMixin, PasswordMixin, UserMixin, db.Model):
    __tablename__ = "owners"

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False)
    name = db.Column(db.String(255), nullable=False)
    kyc_verified = db.Column(db.Boolean, default=False)
    rooms = db.relationship(
        "Room",
        back_populates="owner",
        lazy="dynamic",
        cascade="all, delete-orphan",
    )

    @property
    def role(self) -> str:
        return "owner"

    def get_id(self) -> str:  # type: ignore[override]
        return f"owner:{self.id}"


class Room(TimestampMixin, db.Model):
    __tablename__ = "rooms"

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(255), nullable=False)
    price = db.Column(db.Integer, nullable=False)
    location = db.Column(db.String(255), nullable=False)
    college_nearby = db.Column(db.String(255), nullable=False)
    amenities = db.Column(db.String(255))
    images = db.Column(db.String(255))
    property_type = db.Column(db.String(50), default="shared", nullable=False)
    capacity_total = db.Column(db.Integer, nullable=False, default=1)
    capacity_occupied = db.Column(db.Integer, nullable=False, default=0)
    latitude = db.Column(db.Float)
    longitude = db.Column(db.Float)
    owner_id = db.Column(
        db.Integer,
        db.ForeignKey("owners.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    verified = db.Column(db.Boolean, default=False)
    owner = db.relationship("Owner", back_populates="rooms", lazy="joined")

    @property
    def available_slots(self) -> int:
        return max((self.capacity_total or 0) - (self.capacity_occupied or 0), 0)

    def to_dict(self) -> dict:
        image_url: Optional[str] = None
        if self.images:
            parts = [part.strip() for part in self.images.split(",") if part.strip()]
            if parts:
                candidate = parts[0].lstrip("/")
                if candidate.startswith(("http://", "https://")):
                    image_url = candidate
                else:
                    static_variants = [
                        candidate,
                        f"images/{candidate}",
                        f"uploads/{candidate}",
                    ]
                    for variant in static_variants:
                        static_path = os.path.join(app.static_folder, variant)
                        if os.path.exists(static_path):
                            if has_request_context():
                                image_url = url_for("static", filename=variant, _external=True)
                            else:
                                image_url = f"/static/{variant}".replace("//", "/")
                            break
        amenities_list = []
        if self.amenities:
            amenities_list = [item.strip() for item in self.amenities.split(",") if item.strip()]
        return {
            "id": self.id,
            "title": self.title,
            "price": self.price,
            "location": self.location,
            "college": self.college_nearby,
            "property_type": self.property_type,
            "amenities": amenities_list,
            "image_url": image_url or "https://placehold.co/600x400?text=Roomies",
            "verified": bool(self.verified),
            "owner": {
                "id": self.owner.id,
                "name": self.owner.name,
            }
            if self.owner
            else None,
            "capacity_total": self.capacity_total,
            "capacity_occupied": self.capacity_occupied,
            "available_slots": self.available_slots,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "created_at": self.created_at.isoformat() if getattr(self, "created_at", None) else None,
            "updated_at": self.updated_at.isoformat() if getattr(self, "updated_at", None) else None,
        }


class ContactMessage(TimestampMixin, db.Model):
    __tablename__ = "contact_messages"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(255), nullable=False)
    email = db.Column(db.String(255), nullable=False)
    subject = db.Column(db.String(255), nullable=False)
    message = db.Column(db.Text, nullable=False)
    source = db.Column(db.String(50), nullable=False, default="web")
    disposition = db.Column(db.String(50), nullable=False, default="new")


class Admin(TimestampMixin, PasswordMixin, UserMixin, db.Model):
    __tablename__ = "admins"

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False)
    name = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(32), nullable=False, default="admin")

    def get_id(self) -> str:  # type: ignore[override]
        return f"admin:{self.id}"


class Verification(TimestampMixin, db.Model):
    """User verification with document uploads."""
    __tablename__ = "verifications"

    id = db.Column(db.Integer, primary_key=True)
    user_type = db.Column(db.String(32), nullable=False)  # 'student' or 'owner'
    user_id = db.Column(db.Integer, nullable=False)
    student_id_path = db.Column(db.String(512))
    college_letter_path = db.Column(db.String(512))
    gov_id_path = db.Column(db.String(512))
    electricity_bill_path = db.Column(db.String(512))
    status = db.Column(db.String(32), default="pending", nullable=False)  # pending, verified, rejected
    rejection_reason = db.Column(db.Text)
    reviewed_by = db.Column(db.Integer, db.ForeignKey("admins.id"))
    reviewed_at = db.Column(db.DateTime)

    reviewer = db.relationship("Admin", backref="verifications_reviewed")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "user_type": self.user_type,
            "user_id": self.user_id,
            "status": self.status,
            "rejection_reason": self.rejection_reason,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "reviewed_at": self.reviewed_at.isoformat() if self.reviewed_at else None,
        }


class FlashDeal(TimestampMixin, db.Model):
    """Flash deals - 24hr limited offers with pulsing map markers."""
    __tablename__ = "flash_deals"

    id = db.Column(db.Integer, primary_key=True)
    room_id = db.Column(db.Integer, db.ForeignKey("rooms.id"), nullable=False)
    original_price = db.Column(db.Float, nullable=False)
    deal_price = db.Column(db.Float, nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False)  # Auto-set to +24hrs
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    fee_paid = db.Column(db.Float, default=29.0, nullable=False)  # ₹29 flash deal fee

    room = db.relationship("Room", backref="flash_deals")

    @property
    def is_expired(self) -> bool:
        return datetime.utcnow() > self.expires_at

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "room_id": self.room_id,
            "original_price": self.original_price,
            "deal_price": self.deal_price,
            "discount_percent": round((1 - self.deal_price / self.original_price) * 100, 1),
            "expires_at": self.expires_at.isoformat(),
            "is_active": self.is_active and not self.is_expired,
            "time_remaining_hours": max(0, (self.expires_at - datetime.utcnow()).total_seconds() / 3600),
        }


class ProfileTag(TimestampMixin, db.Model):
    """Roommate matching tags (early_bird, night_owl, introvert, etc)."""
    __tablename__ = "profile_tags"

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("students.id"), nullable=False)
    tag = db.Column(db.String(50), nullable=False)  # early_bird, night_owl, introvert, extrovert, vegetarian, etc.

    student = db.relationship("Student", backref="tags")


class Subscription(TimestampMixin, db.Model):
    """Owner Pro subscriptions - ₹199/mo via Stripe."""
    __tablename__ = "subscriptions"

    id = db.Column(db.Integer, primary_key=True)
    owner_id = db.Column(db.Integer, db.ForeignKey("owners.id"), nullable=False)
    stripe_subscription_id = db.Column(db.String(255), unique=True)
    status = db.Column(db.String(50), default="active")  # active, cancelled, expired
    plan_price = db.Column(db.Float, default=199.0, nullable=False)
    current_period_start = db.Column(db.DateTime)
    current_period_end = db.Column(db.DateTime)
    cancelled_at = db.Column(db.DateTime)

    owner = db.relationship("Owner", backref="subscriptions")

    @property
    def is_active(self) -> bool:
        if self.status != "active":
            return False
        if self.current_period_end:
            return datetime.utcnow() < self.current_period_end
        return True

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "owner_id": self.owner_id,
            "status": self.status,
            "plan_price": self.plan_price,
            "is_active": self.is_active,
            "current_period_end": self.current_period_end.isoformat() if self.current_period_end else None,
        }


class Referral(TimestampMixin, db.Model):
    """Referral tracking - ₹200 wallet credit for both parties."""
    __tablename__ = "referrals"

    id = db.Column(db.Integer, primary_key=True)
    referrer_id = db.Column(db.Integer, db.ForeignKey("students.id"), nullable=False)
    referred_id = db.Column(db.Integer, db.ForeignKey("students.id"))
    referral_code = db.Column(db.String(50), unique=True, nullable=False)
    status = db.Column(db.String(50), default="pending")  # pending, completed
    reward_amount = db.Column(db.Float, default=200.0)

    referrer = db.relationship("Student", foreign_keys=[referrer_id], backref="referrals_made")
    referred = db.relationship("Student", foreign_keys=[referred_id], backref="referrals_received")

class Booking(db.Model):
    __tablename__ = "bookings"
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("students.id"), nullable=False)
    room_id = db.Column(db.Integer, db.ForeignKey("rooms.id"), nullable=False)
    booking_status = db.Column(db.String(50), default="pending")
    payment_status = db.Column(db.String(50), default="pending")
    booking_amount = db.Column(db.Float, default=0.0)
    platform_fee = db.Column(db.Float, default=0.0)
    razorpay_order_id = db.Column(db.String(100))
    razorpay_payment_id = db.Column(db.String(100))
    notification_sent = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    student = db.relationship("Student", backref="bookings")
    room = db.relationship("Room", backref="bookings")

    def calculate_platform_fee(self):
        if self.booking_amount:
            self.platform_fee = self.booking_amount * 0.02
        else:
            self.platform_fee = 0.0

class Wallet(db.Model):
    __tablename__ = "wallets"
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("students.id"), unique=True, nullable=False)
    balance = db.Column(db.Float, default=0.0)
    
    student = db.relationship("Student", backref=db.backref("wallet", uselist=False))

class WalletTransaction(db.Model):
    __tablename__ = "wallet_transactions"
    id = db.Column(db.Integer, primary_key=True)
    wallet_id = db.Column(db.Integer, db.ForeignKey("wallets.id"), nullable=False)
    amount = db.Column(db.Float, nullable=False)
    transaction_type = db.Column(db.String(20), nullable=False)  # credit, debit
    description = db.Column(db.String(200))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    wallet = db.relationship("Wallet", backref="transactions")

class MessMenu(db.Model):
    __tablename__ = "mess_menus"
    id = db.Column(db.Integer, primary_key=True)
    room_id = db.Column(db.Integer, db.ForeignKey("rooms.id"), nullable=False)
    day_of_week = db.Column(db.String(20), nullable=False)
    meal_type = db.Column(db.String(20)) # breakfast, lunch, dinner
    menu_text = db.Column(db.String(200))
    menu_image = db.Column(db.String(200))
    
    # Legacy fields (optional, can remove if not used)
    breakfast = db.Column(db.String(200))
    lunch = db.Column(db.String(200))
    dinner = db.Column(db.String(200))

    room = db.relationship("Room", backref="mess_menus")

class SafetyAudit(db.Model):
    __tablename__ = "safety_audits"
    id = db.Column(db.Integer, primary_key=True)
    room_id = db.Column(db.Integer, db.ForeignKey("rooms.id"), unique=True, nullable=False)
    
    # Safety Features
    fire_extinguisher = db.Column(db.Boolean, default=False)
    cctv_coverage = db.Column(db.Boolean, default=False) # Renamed from cctv to match API
    security_guard = db.Column(db.Boolean, default=False)
    emergency_exit = db.Column(db.Boolean, default=False)
    first_aid_kit = db.Column(db.Boolean, default=False)
    smoke_detector = db.Column(db.Boolean, default=False)
    well_lit_area = db.Column(db.Boolean, default=False)
    gated_community = db.Column(db.Boolean, default=False)
    women_friendly = db.Column(db.Boolean, default=False)
    police_verification = db.Column(db.Boolean, default=False)
    
    last_audit_date = db.Column(db.DateTime, default=datetime.utcnow)
    total_score = db.Column(db.Integer, default=0) # Renamed from audit_score to match API

    room = db.relationship("Room", backref=db.backref("safety_audit", uselist=False))

    def calculate_score(self):
        # Simple scoring: 1 point for each true feature
        features = [
            self.fire_extinguisher, self.cctv_coverage, self.security_guard,
            self.emergency_exit, self.first_aid_kit, self.smoke_detector,
            self.well_lit_area, self.gated_community, self.women_friendly,
            self.police_verification
        ]
        self.total_score = sum(1 for f in features if f)

class Analytics(db.Model):
    __tablename__ = "analytics"
    id = db.Column(db.Integer, primary_key=True)
    metric_type = db.Column(db.String(50), nullable=False)
    count = db.Column(db.Integer, default=0)
    amount = db.Column(db.Float, default=0.0)
    date = db.Column(db.Date, default=datetime.utcnow().date)
    notes = db.Column(db.String(255)) # Added to support notes in analytics

def get_current_owner():
    if current_user.is_authenticated and getattr(current_user, 'role', None) == 'owner':
        return current_user
    return None

def get_current_student():
    if current_user.is_authenticated and getattr(current_user, 'role', None) == 'student':
        return current_user
    return None

# ---------------------------------------------------------------------------
# Search Index Initialization (Must be after Models)
# ---------------------------------------------------------------------------
def rebuild_search_index():
    """Populate the Trie with current database data."""
    with app.app_context():
        try:
            # Check if tables exist before querying
            inspector = inspect(db.engine)
            if not inspector.has_table("rooms"):
                return

            rooms = Room.query.all()
            for room in rooms:
                # Index title, location, and college
                search_trie.insert(room.title, room.id)
                search_trie.insert(room.location, room.id)
                search_trie.insert(room.college_nearby, room.id)
            app.logger.info(f"Search index rebuilt with {len(rooms)} rooms.")
        except Exception as e:
            app.logger.error(f"Failed to rebuild search index: {e}")

# Rebuild index on startup
rebuild_search_index()

# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.route("/")
def home():
    return render_template("index.html")


@app.route("/explore")
def explore():
    return render_template("explore.html")


@app.route("/list-room")
@login_required
def list_room():
    """Page for owners to list a new room."""
    # Debug print to help diagnose role issues
    user_role = getattr(current_user, 'role', 'unknown')
    print(f"DEBUG: /list-room accessed by User: {current_user.get_id()}, Role: {user_role}")

    # Check role explicitly (safer than isinstance with proxies)
    if user_role != 'owner':
        flash(f"Access denied. You are logged in as a '{user_role}'. Only Owners can list properties.", "warning")
        return redirect(url_for('home'))
        
    return render_template("list_room.html")


@app.route("/room/<int:room_id>")
def room_details(room_id):
    """Room details page."""
    room = Room.query.get_or_404(room_id)
    return render_template("room_details.html", room=room)


@app.route("/verify")
@login_required
def verify_page():
    """User verification page with document upload."""
    # Get verification status
    verification_status = None
    rejection_reason = None
    
    if hasattr(current_user, 'role'):
        user_type = current_user.role
        user_id = current_user.id
        
        verification = Verification.query.filter_by(
            user_type=user_type,
            user_id=user_id
        ).order_by(Verification.created_at.desc()).first()
        
        if verification:
            verification_status = verification.status
            rejection_reason = verification.rejection_reason
    
    return render_template(
        "verify_upload.html",
        verification_status=verification_status,
        rejection_reason=rejection_reason
    )


@app.route("/api/verification/upload", methods=["POST"])
@login_required
def upload_verification():
    """Handle verification document uploads."""
    try:
        if not hasattr(current_user, 'role'):
            return jsonify({"error": "Invalid user"}), 400
        
        user_type = current_user.role
        user_id = current_user.id
        
        # Create uploads directory if it doesn't exist
        upload_dir = os.path.join(app.root_path, 'static', 'uploads', 'verifications')
        os.makedirs(upload_dir, exist_ok=True)
        
        # Get uploaded files
        student_id = request.files.get('student_id')
        college_letter = request.files.get('college_letter')
        gov_id = request.files.get('gov_id')
        electricity_bill = request.files.get('electricity_bill')
        
        # Validate based on user type
        if user_type == 'student':
            if not student_id or not gov_id:
                return jsonify({"error": "Student ID and Government ID are required for students"}), 400
        elif user_type == 'owner':
            if not gov_id or not electricity_bill:
                return jsonify({"error": "Government ID and Electricity Bill are required for owners"}), 400
        
        # Validate file sizes (5MB max)
        max_size = 5 * 1024 * 1024
        for file in [student_id, college_letter, gov_id, electricity_bill]:
            if file and file.filename:
                file.seek(0, 2)  # Seek to end
                size = file.tell()
                file.seek(0)  # Reset
                if size > max_size:
                    return jsonify({"error": f"File {file.filename} exceeds 5MB limit"}), 400
        
        # Save files with unique names
        timestamp = datetime.utcnow().strftime('%Y%m%d_%H%M%S')
        
        student_id_path = None
        if student_id and student_id.filename:
            ext = os.path.splitext(student_id.filename)[1]
            filename = f"{user_type}_{user_id}_studentid_{timestamp}{ext}"
            filepath = os.path.join(upload_dir, filename)
            student_id.save(filepath)
            student_id_path = f"uploads/verifications/{filename}"
        
        college_letter_path = None
        if college_letter and college_letter.filename:
            ext = os.path.splitext(college_letter.filename)[1]
            filename = f"{user_type}_{user_id}_college_{timestamp}{ext}"
            filepath = os.path.join(upload_dir, filename)
            college_letter.save(filepath)
            college_letter_path = f"uploads/verifications/{filename}"
        
        gov_id_path = None
        if gov_id and gov_id.filename:
            ext = os.path.splitext(gov_id.filename)[1]
            filename = f"{user_type}_{user_id}_govid_{timestamp}{ext}"
            filepath = os.path.join(upload_dir, filename)
            gov_id.save(filepath)
            gov_id_path = f"uploads/verifications/{filename}"
        
        electricity_bill_path = None
        if electricity_bill and electricity_bill.filename:
            ext = os.path.splitext(electricity_bill.filename)[1]
            filename = f"{user_type}_{user_id}_electricity_{timestamp}{ext}"
            filepath = os.path.join(upload_dir, filename)
            electricity_bill.save(filepath)
            electricity_bill_path = f"uploads/verifications/{filename}"
        
        # Create verification record
        verification = Verification(
            user_type=user_type,
            user_id=user_id,
            student_id_path=student_id_path,
            college_letter_path=college_letter_path,
            gov_id_path=gov_id_path,
            electricity_bill_path=electricity_bill_path,
            status="pending"
        )
        
        db.session.add(verification)
        
        # Update user verified status to pending
        if user_type == 'student':
            student = Student.query.get(user_id)
            if student:
                student.verified = False
                
                # ============================================================
                # HYBRID VERIFICATION (n8n -> Fallback to Local AI)
                # ============================================================
                if student_id_path:
                    try:
                        abs_image_path = os.path.join(app.root_path, 'static', student_id_path)
                        
                        # 1. Try n8n Cloud Verification first
                        n8n_result = trigger_n8n_verification(
                            user_id=student.id,
                            user_name=student.name,
                            email=student.email,
                            file_path=abs_image_path
                        )
                        
                        if n8n_result and n8n_result.get("verified"):
                            # n8n Success
                            verification.status = "verified"
                            verification.rejection_reason = "Verified by n8n Cloud Agent"
                            verification.reviewed_at = datetime.utcnow()
                            student.verified = True
                            app.logger.info(f"User {user_id} verified via n8n.")
                        else:
                            # 2. Fallback to Local OpenCV/Gemini
                            app.logger.info("n8n verification failed/skipped. Falling back to local AI...")
                            result = process_verification(abs_image_path, student)
                            
                            if result["verified"]:
                                verification.status = "verified"
                                verification.rejection_reason = "Verified by Local AI (Fallback)"
                                verification.reviewed_at = datetime.utcnow()
                                student.verified = True
                                app.logger.info(f"User {user_id} verified via Local AI.")
                            else:
                                app.logger.info(f"User {user_id} verification failed: {result['message']}")
                                verification.rejection_reason = f"AI Check Failed: {result['message']}"
                            
                    except Exception as e:
                        app.logger.error(f"Verification error: {e}")
                # ============================================================
        
        elif user_type == 'owner':
            owner = Owner.query.get(user_id)
            if owner:
                owner.kyc_verified = False
                
                # ============================================================
                # AUTOMATED VERIFICATION FOR OWNERS
                # ============================================================
                # Check Electricity Bill (preferred for address) or Gov ID
                image_to_verify = None
                if electricity_bill_path:
                    image_to_verify = electricity_bill_path
                elif gov_id_path:
                    image_to_verify = gov_id_path
                
                if image_to_verify:
                    try:
                        abs_image_path = os.path.join(app.root_path, 'static', image_to_verify)
                        result = process_verification(abs_image_path, owner)
                        
                        if result["verified"]:
                            verification.status = "verified"
                            verification.rejection_reason = "Auto-verified by AI System"
                            verification.reviewed_at = datetime.utcnow()
                            owner.kyc_verified = True
                            app.logger.info(f"Owner {user_id} auto-verified successfully.")
                        else:
                            app.logger.info(f"Owner {user_id} auto-verification failed: {result['message']}")
                            verification.rejection_reason = f"AI Check Failed: {result['message']}"
                    except Exception as e:
                        app.logger.error(f"Auto-verification error: {e}")
                # ============================================================
        
        db.session.commit();
        
        return jsonify({
            "success": True,
            "message": "Documents uploaded. AI Verification initiated."
        }), 200
        
    except Exception as e:
        db.session.rollback()
        app.logger.error(f"Verification upload error: {e}")
        return jsonify({"error": str(e)}), 500


@app.route("/discover")
def discover():
    return render_template("discover.html")


@app.route("/findmate")
def findmate():
    return render_template("findmate.html")


@app.route("/ai-matching")
def ai_matching():
    return render_template("ai_matching.html")


@app.route("/about")
def about():
    return render_template("about.html")


@app.route("/faq")
def faq():
    """Frequently Asked Questions page."""
    return render_template("faq.html")


@app.route("/features")
def features_guide():
    """Interactive features guide and navigation."""
    return render_template("features.html")


@app.route("/map-test")
def map_test():
    """Simple map test page."""
    return render_template("map-test.html")


@app.route("/contact", methods=["GET", "POST"])
def contact():
    if request.method == "POST":
        try:
            data = request.get_json() if request.is_json else request.form
            name = (data.get("name") or "").strip()
            email = (data.get("email") or "").strip()
            subject = (data.get("subject") or "General Inquiry").strip()
            message = (data.get("message") or "").strip()

            if not all([name, email, message]):
                return jsonify({"error": "Please fill all required fields"}), 400

            contact_msg = ContactMessage(
                name=name,
                email=email,
                subject=subject,
                message=message,
                source="web"
            )
            db.session.add(contact_msg)
            db.session.commit()

            if request.is_json:
                return jsonify({"success": True, "message": "Message sent successfully"})
            flash("Message sent successfully! We'll get back to you soon.", "success")
            return redirect(url_for("contact"))

        except Exception as e:
            app.logger.exception("Contact form error")
            if request.is_json:
                return jsonify({"error": "Failed to send message"}), 500
            flash("Failed to send message. Please try again.", "error")
            return redirect(url_for("contact"))

    return render_template("contact.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        role = (request.form.get("role") or "").strip().lower()

        if role not in {"student", "owner"}:
            flash("Please choose a valid role.", "error")
            return redirect(url_for("login"))

        model = Student if role == "student" else Owner
        user = model.query.filter(func.lower(model.email) == email).first()

        if user is None or not user.verify_password(password):
            flash("Invalid email or password.", "error")
            return redirect(url_for("login"))

        login_user(user)
        flash("Welcome back to Roomies!", "success")
        return redirect(url_for("home"))

    return render_template("login.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        name = (request.form.get("name") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        college = (request.form.get("college") or "").strip() or "Unknown"
        role = (request.form.get("role") or "student").strip().lower()

        if not all([name, email, password]):
            flash("Please fill in all required fields.", "error")
            return redirect(url_for("signup"))

        email_taken = (
            Owner.query.filter(func.lower(Owner.email) == email).first()
            or Student.query.filter(func.lower(Student.email) == email).first()
        )
        if email_taken:
            flash("An account with that email already exists.", "error")
            return redirect(url_for("signup"))

        if role == "owner":
            owner = Owner(email=email, name=name, kyc_verified=False)
            owner.set_password(password)
            db.session.add(owner)
            db.session.commit()
            flash("Owner account created. Please sign in.", "success")
            return redirect(url_for("login"))

        student = Student(email=email, name=name, college=college, role="student")
        student.set_password(password)
        db.session.add(student)
        db.session.commit()
        login_user(student)
        flash("Account created successfully!", "success")
        return redirect(url_for("home"))

    return render_template("signup.html")


@app.route("/logout")
@login_required
def logout():
    logout_user()
    flash("You have been signed out.", "info")
    return redirect(url_for("home"))


@app.route("/settings")
@login_required
def settings():
    """User settings page."""
    return render_template("settings.html")


# ---------------------------------------------------------------------------
# Routes - APIs
# ---------------------------------------------------------------------------
@app.route("/api/rooms")
def api_rooms():
    try:
        include_unverified = request.args.get("include_unverified", "0").lower() in {"1", "true", "yes"}
        college = (request.args.get("college") or "").strip()
        city = (request.args.get("city") or "").strip()
        search = (request.args.get("q") or "").strip()
        property_type = (request.args.get("property_type") or "").strip().lower()
        max_rent = request.args.get("max_rent", type=int)
        min_available = request.args.get("min_available", type=int)
        limit = request.args.get("limit", type=int) or 50
        offset = request.args.get("offset", type=int) or 0
        sort_key = (request.args.get("sort") or "price_asc").lower()

        query = Room.query
        if not include_unverified:
            query = query.filter(Room.verified.is_(True))
        if college:
            query = query.filter(Room.college_nearby.ilike(f"%{college}%"))
        if city:
            query = query.filter(Room.location.ilike(f"%{city}%"))
        if search:
            like = f"%{search}%"
            query = query.filter(
                or_(
                    Room.title.ilike(like),
                    Room.location.ilike(like),
                    Room.college_nearby.ilike(like),
                )
            )
        if property_type:
            query = query.filter(func.lower(Room.property_type) == property_type)
        if max_rent is not None:
            query = query.filter(Room.price <= max_rent)
        if min_available is not None:
            query = query.filter((Room.capacity_total - Room.capacity_occupied) >= min_available)

        sort_map = {
            "price_desc": Room.price.desc(),
            "price_asc": Room.price.asc(),
            "newest": Room.created_at.desc(),
            "slots_desc": (Room.capacity_total - Room.capacity_occupied).desc(),
        }
        order_clause = sort_map.get(sort_key, sort_map["price_asc"])
        query = query.order_by(order_clause, Room.id.asc())

        total = query.count()
        rooms = query.offset(offset).limit(limit).all()

        return jsonify(
            {
                "rooms": [room.to_dict() for room in rooms],
                "meta": {
                    "total": total,
                    "returned": len(rooms),
                    "offset": offset,
                    "limit": limit,
                },
            }
        )
    except SQLAlchemyError:
        app.logger.exception("Room search failed", extra={"args": request.args})
        return jsonify({"error": "Unable to fetch rooms at this time."}), 500

@app.route("/api/colleges")
def api_colleges():
    """Get list of unique colleges for autocomplete/filter."""
    try:
        colleges = db.session.query(Room.college_nearby).distinct().order_by(Room.college_nearby).all()
        return jsonify([c[0] for c in colleges if c[0]])
    except Exception as e:
        app.logger.error(f"Failed to fetch colleges: {e}")
        return jsonify([]), 500

@app.route("/api/owner/listings", methods=["POST"])
@login_required
def create_listing():
    owner = get_current_owner()
    if owner is None:
        return jsonify({"error": "Only owners can publish listings."}), 403

    payload = request.get_json(silent=True) or {}

    required_fields = {
        "title": str,
        "price": int,
        "location": str,
        "college": str,
        "property_type": str,
        "capacity_total": int,
    }

    missing = [field for field in required_fields if payload.get(field) in (None, "")]
    if missing:
        return jsonify({"error": f"Missing required fields: {', '.join(missing)}"}), 400

    try:
        total_capacity = int(payload["capacity_total"])
        occupied = int(payload.get("capacity_occupied", 0))
        price = int(payload["price"])
    except (TypeError, ValueError):
        return jsonify({"error": "Capacity and price must be numeric."}), 400

    occupied = max(min(occupied, total_capacity), 0)
    images = payload.get("images") or ""
    if isinstance(images, list):
        images = ",".join(images)

    def _to_float(field: str) -> Optional[float]:
        raw = payload.get(field)
        if raw in (None, ""):
            return None
        try:
            return float(raw)
        except (TypeError, ValueError):
            raise ValueError(f"{field} must be numeric")

    try:
        latitude = _to_float("latitude")
        longitude = _to_float("longitude")
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    room = Room(
        title=payload["title"].strip(),
        price=price,
        location=payload["location"].strip(),
        college_nearby=payload["college"].strip(),
        amenities=payload.get("amenities", ""),
        images=images,
        property_type=payload.get("property_type", "shared").strip().lower() or "shared",
        capacity_total=total_capacity,
        capacity_occupied=occupied,
        latitude=latitude,
        longitude=longitude,
        verified=False,
        owner=owner,
    )
    room.capacity_total = max(room.capacity_total, 1)
    room.capacity_occupied = min(max(room.capacity_occupied, 0), room.capacity_total)

    try:
        db.session.add(room)
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        app.logger.exception("Failed to create listing", extra={"owner": owner.id})
        return jsonify({"error": "We could not publish this listing just yet."}), 500

    return jsonify(room.to_dict()), 201


@app.route("/api/search/autocomplete")
def search_autocomplete():
    """
    DSA-powered Autocomplete Search using Trie.
    Returns rooms that match the prefix.
    """
    query = request.args.get("q", "").strip()
    if not query:
        return jsonify({"results": []})
    
    # 1. Search Trie for matching Room IDs
    room_ids = search_trie.search(query)
    
    if not room_ids:
        return jsonify({"results": []})
    
    # 2. Fetch full room details from DB
    # Optimization: In a real app, cache these or store minimal data in Trie
    rooms = Room.query.filter(Room.id.in_(room_ids)).limit(20).all()
    
    return jsonify({
        "results": [room.to_dict() for room in rooms],
        "count": len(rooms)
    })


# ---------------------------------------------------------------------------
# Admin routes
# ---------------------------------------------------------------------------
@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""

        admin = Admin.query.filter(func.lower(Admin.email) == email).first()

        if admin is None or not admin.verify_password(password):
            flash("Invalid admin credentials.", "error")
            return redirect(url_for("admin_login"))

        login_user(admin)
        flash("Welcome to Roomies Admin Panel!", "success")
        return redirect(url_for("admin_dashboard"))

    return render_template("admin/login.html")


@app.route("/admin")
@app.route("/admin/dashboard")
@admin_required
def admin_dashboard():
    # Analytics queries
    total_users = Student.query.count() + Owner.query.count()
    total_students = Student.query.count()
    total_owners = Owner.query.count()
    total_listings = Room.query.count()
    verified_listings = Room.query.filter_by(verified=True).count()
    pending_listings = Room.query.filter_by(verified=False).count()
    total_messages = ContactMessage.query.count()
    
    # Revenue analytics
    from datetime import date
    from sqlalchemy import extract
    
    today = date.today()
    current_month_revenue = db.session.query(
        Analytics.metric_type,
        func.sum(Analytics.amount).label('total'),
        func.sum(Analytics.count).label('transactions')
    ).filter(
        extract('month', Analytics.date) == today.month,
        extract('year', Analytics.date) == today.year
    ).group_by(Analytics.metric_type).all()
    
    # Calculate total revenue
    total_revenue = sum(row.total for row in current_month_revenue if row.total)
    
    # Active subscriptions
    active_subscriptions = Subscription.query.filter_by(status="active").count()
    
    # Active flash deals
    active_flash_deals = FlashDeal.query.filter(
        FlashDeal.is_active == True,
        FlashDeal.expires_at > datetime.utcnow()
    ).count()
    
    # Total bookings
    total_bookings = Booking.query.count()
    confirmed_bookings = Booking.query.filter_by(booking_status="confirmed").count()
    
    # Wallet balances
    total_wallet_balance = db.session.query(func.sum(Wallet.balance)).scalar() or 0.0
    
    # Listings by city
    listings_by_city = db.session.query(
        Room.location,
        func.count(Room.id).label('count')
    ).group_by(Room.location).order_by(func.count(Room.id).desc()).limit(10).all()
    
    # Top colleges
    top_colleges = db.session.query(
        Room.college_nearby,
        func.count(Room.id).label('count')
    ).group_by(Room.college_nearby).order_by(func.count(Room.id).desc()).limit(10).all()
    
    # Recent listings
    recent_listings = Room.query.order_by(Room.created_at.desc()).limit(10).all()
    
    # Revenue breakdown
    revenue_breakdown = {}
    for row in current_month_revenue:
        revenue_breakdown[row.metric_type] = {
            'amount': row.total,
            'count': row.transactions
        }
    
    return render_template(
        "admin/dashboard.html",
        total_users=total_users,
        total_students=total_students,
        total_owners=total_owners,
        total_listings=total_listings,
        verified_listings=verified_listings,
        pending_listings=pending_listings,
        total_messages=total_messages,
        listings_by_city=listings_by_city,
        top_colleges=top_colleges,
        recent_listings=recent_listings,
        total_revenue=total_revenue,
        revenue_breakdown=revenue_breakdown,
        active_subscriptions=active_subscriptions,
        active_flash_deals=active_flash_deals,
        total_bookings=total_bookings,
        confirmed_bookings=confirmed_bookings,
        total_wallet_balance=total_wallet_balance,
    )


@app.route("/admin/verifications")
@admin_required
def admin_verifications():
    """Admin page to review verification requests."""
    # Get all verifications with user details
    verifications = Verification.query.order_by(
        Verification.created_at.desc()
    ).all()
    
    # Enrich with user details
    enriched_verifications = []
    for verification in verifications:
        if verification.user_type == 'student':
            user = Student.query.get(verification.user_id)
            user_college = user.college if user else None
        else:
            user = Owner.query.get(verification.user_id)
            user_college = None
        
        if user:
            enriched_verifications.append({
                'id': verification.id,
                'user_name': user.name,
                'user_email': user.email,
                'user_type': verification.user_type,
                'user_college': user_college,
                'student_id_path': verification.student_id_path,
                'college_letter_path': verification.college_letter_path,
                'gov_id_path': verification.gov_id_path,
                'electricity_bill_path': verification.electricity_bill_path,
                'status': verification.status,
                'rejection_reason': verification.rejection_reason,
                'created_at': verification.created_at,
                'reviewed_at': verification.reviewed_at
            })
    
    # Calculate stats
    stats = {
        'total': len(verifications),
        'pending': Verification.query.filter_by(status='pending').count(),
        'verified': Verification.query.filter_by(status='verified').count(),
        'rejected': Verification.query.filter_by(status='rejected').count(),
    }
    
    return render_template(
        "admin_verifications.html",
        verifications=enriched_verifications,
        stats=stats
    )


@app.route("/api/admin/verification/<int:verification_id>/approve", methods=["POST"])
@admin_required
def approve_verification(verification_id):
    """Approve a verification request."""
    try:
        verification = Verification.query.get(verification_id)
        if not verification:
            return jsonify({"error": "Verification not found"}), 404
        
        verification.status = 'verified'
        verification.reviewed_by = current_user.id
        verification.reviewed_at = datetime.utcnow()
        
        # Update user verified status
        if verification.user_type == 'student':
            user = Student.query.get(verification.user_id)
            if user:
                user.verified = True
        elif verification.user_type == 'owner':
            user = Owner.query.get(verification.user_id)
            if user:
                user.kyc_verified = True
        
        db.session.commit()
        
        return jsonify({
            "success": True,
            "message": "Verification approved successfully"
        }), 200
        
    except Exception as e:
        db.session.rollback()
        app.logger.error(f"Error approving verification: {e}")
        return jsonify({"error": str(e)}), 500


@app.route("/api/admin/verification/<int:verification_id>/reject", methods=["POST"])
@admin_required
def reject_verification(verification_id):
    """Reject a verification request."""
    try:
        data = request.get_json()
        reason = data.get('reason', 'Documents do not meet requirements')
        
        verification = Verification.query.get(verification_id)
        if not verification:
            return jsonify({"error": "Verification not found"}), 404
        
        verification.status = 'rejected'
        verification.rejection_reason = reason
        verification.reviewed_by = current_user.id
        verification.reviewed_at = datetime.utcnow()
        
        # Update user verified status
        if verification.user_type == 'student':
            user = Student.query.get(verification.user_id)
            if user:
                user.verified = False
        elif verification.user_type == 'owner':
            user = Owner.query.get(verification.user_id)
            if user:
                user.kyc_verified = False
        
        db.session.commit()
        
        return jsonify({
            "success": True,
            "message": "Verification rejected"
        }), 200
        
    except Exception as e:
        db.session.rollback()
        app.logger.error(f"Error rejecting verification: {e}")
        return jsonify({"error": str(e)}), 500


@app.route("/admin/listings")
@admin_required
def admin_listings():
    page = request.args.get("page", 1, type=int)
    status_filter = request.args.get("status", "all")
    
    query = Room.query
    if status_filter == "pending":
        query = query.filter_by(verified=False)
    elif status_filter == "verified":
        query = query.filter_by(verified=True)
    
    per_page = getattr(config, "ITEMS_PER_PAGE", 50) if config else 50
    pagination = query.order_by(Room.created_at.desc()).paginate(
        page=page, per_page=per_page, error_out=False
    )
    
    return render_template(
        "admin/listings.html",
        listings=pagination.items,
        pagination=pagination,
        status_filter=status_filter,
    )


@app.route("/admin/listings/<int:listing_id>/approve", methods=["POST"])
@admin_required
def approve_listing(listing_id):
    room = Room.query.get_or_404(listing_id)
    room.verified = True
    try:
        db.session.commit()
        flash(f"Listing '{room.title}' has been approved.", "success")
    except SQLAlchemyError:
        db.session.rollback()
        flash("Failed to approve listing.", "error")
    return redirect(request.referrer or url_for("admin_listings"))


@app.route("/admin/listings/<int:listing_id>/reject", methods=["POST"])
@admin_required
def reject_listing(listing_id):
    room = Room.query.get_or_404(listing_id)
    room.verified = False
    try:
        db.session.commit()
        flash(f"Listing '{room.title}' has been rejected.", "warning")
    except SQLAlchemyError:
        db.session.rollback()
        flash("Failed to reject listing.", "error")
    return redirect(request.referrer or url_for("admin_listings"))


@app.route("/admin/listings/<int:listing_id>/delete", methods=["POST"])
@admin_required
def delete_listing(listing_id):
    room = Room.query.get_or_404(listing_id)
    title = room.title
    try:
        db.session.delete(room)
        db.session.commit()
        flash(f"Listing '{title}' has been deleted.", "success")
    except SQLAlchemyError:
        db.session.rollback()
        flash("Failed to delete listing.", "error")
    return redirect(request.referrer or url_for("admin_listings"))


@app.route("/admin/users")
@admin_required
def admin_users():
    page = request.args.get("page", 1, type=int)
    role_filter = request.args.get("role", "all")
    
    per_page = getattr(config, "ITEMS_PER_PAGE", 50) if config else 50
    
    if role_filter == "students":
        students = Student.query.order_by(Student.created_at.desc()).paginate(
            page=page, per_page=per_page, error_out=False
        )
        owners = None
    elif role_filter == "owners":
        owners = Owner.query.order_by(Owner.created_at.desc()).paginate(
            page=page, per_page=per_page, error_out=False
        )
        students = None
    else:
        students = Student.query.order_by(Student.created_at.desc()).limit(25).all()
        owners = Owner.query.order_by(Owner.created_at.desc()).limit(25).all()
    
    return render_template(
        "admin/users.html",
        students=students,
        owners=owners,
        role_filter=role_filter,
    )


@app.route("/admin/users/students/<int:user_id>/verify", methods=["POST"])
@admin_required
def verify_student(user_id):
    student = Student.query.get_or_404(user_id)
    student.verified = True
    try:
        db.session.commit()
        flash(f"Student '{student.name}' has been verified.", "success")
    except SQLAlchemyError:
        db.session.rollback()
        flash("Failed to verify student.", "error")
    return redirect(request.referrer or url_for("admin_users"))


@app.route("/admin/users/owners/<int:user_id>/verify", methods=["POST"])
@admin_required
def verify_owner(user_id):
    owner = Owner.query.get_or_404(user_id)
    owner.kyc_verified = True
    try:
        db.session.commit()
        flash(f"Owner '{owner.name}' has been verified.", "success")
    except SQLAlchemyError:
        db.session.rollback()
        flash("Failed to verify owner.", "error")
    return redirect(request.referrer or url_for("admin_users"))


@app.route("/admin/messages")
@admin_required
def admin_messages():
    page = request.args.get("page", 1, type=int)
    per_page = getattr(config, "ITEMS_PER_PAGE", 50) if config else 50
    
    pagination = ContactMessage.query.order_by(ContactMessage.created_at.desc()).paginate(
        page=page, per_page=per_page, error_out=False
    )
    
    return render_template(
        "admin/messages.html",
        messages=pagination.items,
        pagination=pagination,
    )


@app.route("/admin/logout")
@admin_required
def admin_logout():
    logout_user()
    flash("You have been logged out.", "info")
    return redirect(url_for("admin_login"))


@app.route("/admin/export/<entity>")
@login_required
@admin_required
def admin_export_entity(entity):
    """Export specific data entity to Excel."""
    try:
        import pandas as pd
        import io
        
        output = io.BytesIO()
        filename = f'roomies_{entity}_{datetime.now().strftime("%Y%m%d_%H%M%S")}.xlsx'
        
        with pd.ExcelWriter(output, engine='openpyxl') as writer:
            if entity == 'hostels':
                rooms = Room.query.all()
                data = [{
                    "id": r.id, "title": r.title, "price": r.price, 
                    "location": r.location, "college": r.college_nearby,
                    "latitude": r.latitude, "longitude": r.longitude,
                    "owner_id": r.owner_id, "verified": r.verified,
                    "property_type": r.property_type, "capacity_total": r.capacity_total
                } for r in rooms]
                pd.DataFrame(data).to_excel(writer, sheet_name='Rooms', index=False)
                
            elif entity == 'owners':
                owners = Owner.query.all()
                data = [{
                    "id": o.id, "name": o.name, "email": o.email, 
                    "kyc_verified": o.kyc_verified
                } for o in owners]
                pd.DataFrame(data).to_excel(writer, sheet_name='Owners', index=False)
                
            elif entity == 'students':
                students = Student.query.all()
                data = [{
                    "id": s.id, "name": s.name, "email": s.email, 
                    "college": s.college, "verified": s.verified
                } for s in students]
                pd.DataFrame(data).to_excel(writer, sheet_name='Students', index=False)
            
            else:
                flash("Invalid entity type", "error")
                return redirect(url_for("admin_dashboard"))

        output.seek(0)
        return send_file(
            output,
            mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            as_attachment=True,
            download_name=filename
        )
    except Exception as e:
        app.logger.error(f"Export failed: {e}")
        flash(f"Export failed: {str(e)}", "danger")
        return redirect(url_for("admin_dashboard"))

@app.route("/admin/import/<entity>", methods=["POST"])
@login_required
@admin_required
def admin_import_entity(entity):
    """Import specific data entity from Excel."""
    try:
        import pandas as pd
        
        if 'file' not in request.files:
            flash("No file part", "error")
            return redirect(url_for("admin_dashboard"))
        
        file = request.files['file']
        if file.filename == '':
            flash("No selected file", "error")
            return redirect(url_for("admin_dashboard"))
            
        if file:
            xls = pd.ExcelFile(file)
            # Default sheet name matches entity, but allow fallback to first sheet
            sheet_name = entity.capitalize()
            if entity == 'hostels': sheet_name = 'Rooms'
            
            if sheet_name not in xls.sheet_names:
                # If specific sheet not found, try the first sheet
                df = pd.read_excel(xls, 0)
            else:
                df = pd.read_excel(xls, sheet_name)
            
            if entity == 'owners':
                count = 0
                for _, row in df.iterrows():
                    email = str(row.get('email', '')).strip()
                    if email and email != 'nan':
                        owner = Owner.query.filter_by(email=email).first()
                        if not owner:
                            owner = Owner(
                                email=email,
                                name=row.get('name', 'Unknown'),
                                kyc_verified=bool(row.get('kyc_verified', False))
                            )
                            owner.set_password("welcome123")
                            db.session.add(owner)
                            count += 1
                flash(f"Imported {count} owners.", "success")

            elif entity == 'students':
                count = 0
                for _, row in df.iterrows():
                    email = str(row.get('email', '')).strip()
                    if email and email != 'nan':
                        student = Student.query.filter_by(email=email).first()
                        if not student:
                            student = Student(
                                email=email,
                                name=row.get('name', 'Unknown'),
                                college=row.get('college', 'Unknown'),
                                verified=bool(row.get('verified', False))
                            )
                            student.set_password("welcome123")
                            db.session.add(student)
                            count += 1
                flash(f"Imported {count} students.", "success")

            elif entity == 'hostels':
                count = 0
                # Ensure system owner exists
                system_owner = Owner.query.filter_by(email="system@roomies.in").first()
                if not system_owner:
                    system_owner = Owner(email="system@roomies.in", name="System", kyc_verified=True)
                    system_owner.set_password("system123")
                    db.session.add(system_owner)
                    db.session.commit()

                for _, row in df.iterrows():
                    title = row.get('title', 'Untitled')
                    location = row.get('location', 'Unknown')
                    
                    # Try to find owner
                    owner_email = str(row.get('owner_email', '')).strip()
                    owner = None
                    if owner_email and owner_email != 'nan':
                        owner = Owner.query.filter_by(email=owner_email).first()
                    
                    if not owner:
                        owner = system_owner

                    existing_room = Room.query.filter_by(title=title, location=location).first()
                    if not existing_room:
                        room = Room(
                            title=title,
                            price=float(row.get('price', 0)),
                            location=location,
                            college_nearby=row.get('college', 'Unknown'),
                            latitude=float(row.get('latitude', 0.0)) if pd.notna(row.get('latitude')) else None,
                            longitude=float(row.get('longitude', 0.0)) if pd.notna(row.get('longitude')) else None,
                            owner_id=owner.id,
                            verified=bool(row.get('verified', False)),
                            property_type=row.get('property_type', 'shared'),
                            capacity_total=int(row.get('capacity_total', 1))
                        )
                        db.session.add(room)
                        count += 1
                flash(f"Imported {count} hostels.", "success")
            
            db.session.commit()
            if entity == 'hostels':
                rebuild_search_index()
            
    except Exception as e:
        db.session.rollback()
        app.logger.error(f"Import failed: {e}")
        flash(f"Import failed: {str(e)}", "error")
        
    return redirect(url_for("admin_dashboard"))


# ============= FLASH DEALS API =============

@app.route("/api/flash-deals", methods=["GET"])
def get_flash_deals():
    """Get all active flash deals (not expired)."""
    try:
        now = datetime.utcnow()
        deals = FlashDeal.query.filter(
            FlashDeal.is_active == True,
            FlashDeal.expires_at > now
        ).all()
        
        return jsonify({
            "deals": [deal.to_dict() for deal in deals],
            "count": len(deals),
        })
    except SQLAlchemyError:
        app.logger.exception("Failed to fetch flash deals")
        return jsonify({"error": "Unable to fetch flash deals"}), 500


@app.route("/api/flash-deals/create", methods=["POST"])
@login_required
def create_flash_deal():
    """Create a flash deal (owners only) - ₹29 fee."""
    owner = get_current_owner()
    if owner is None:
        return jsonify({"error": "Only owners can create flash deals."}), 403
    
    try:
        data = request.get_json()
        room_id = data.get("room_id")
        deal_price = data.get("deal_price")
        
        room = Room.query.filter_by(id=room_id, owner_id=owner.id).first()
        if not room:
            return jsonify({"error": "Room not found or not yours."}), 404
        
        # Check if already has active deal
        existing = FlashDeal.query.filter_by(
            room_id=room_id,
            is_active=True
        ).filter(FlashDeal.expires_at > datetime.utcnow()).first()
        
        if existing:
            return jsonify({"error": "Room already has an active flash deal."}), 400
        
        deal = FlashDeal(
            room_id=room_id,
            original_price=room.price,
            deal_price=deal_price,
            expires_at=datetime.utcnow() + timedelta(hours=24),
            is_active=True,
            fee_paid=29.0,
        )
        db.session.add(deal)
        
        # Record revenue in analytics
        analytics = Analytics(
            date=datetime.utcnow().date(),
            metric_type="flash_deal_revenue",
            amount=29.0,
            count=1,
            notes=f"Flash deal created for room {room_id}",
        )
        db.session.add(analytics)
        
        db.session.commit()
        
        return jsonify({
            "success": True,
            "deal": deal.to_dict(),
            "message": "Flash deal created! ₹29 fee charged.",
        })
    except SQLAlchemyError:
        db.session.rollback()
        app.logger.exception("Failed to create flash deal")
        return jsonify({"error": "Failed to create flash deal"}), 500


@app.route("/api/flash-deals/<int:deal_id>/deactivate", methods=["POST"])
@login_required
def deactivate_flash_deal(deal_id):
    """Deactivate a flash deal early."""
    owner = get_current_owner()
    if owner is None:
        return jsonify({"error": "Only owners can deactivate deals."}), 403
    
    deal = FlashDeal.query.get_or_404(deal_id)
    if deal.room.owner_id != owner.id:
        return jsonify({"error": "Not your deal."}), 403
    
    deal.is_active = False
    try:
        db.session.commit()
        return jsonify({"success": True, "message": "Flash deal deactivated."})
    except SQLAlchemyError:
        db.session.rollback()
        return jsonify({"error": "Failed to deactivate deal"}), 500


# ============= SUBSCRIPTIONS API (Stripe) =============

@app.route("/api/subscriptions/create", methods=["POST"])
@login_required
def create_subscription():
    """Create Owner Pro subscription - ₹199/mo."""
    owner = get_current_owner()
    if owner is None:
        return jsonify({"error": "Only owners can subscribe."}), 403
    
    # Check if already subscribed
    existing = Subscription.query.filter_by(
        owner_id=owner.id,
        status="active"
    ).first()
    
    if existing and existing.is_active:
        return jsonify({"error": "You already have an active subscription."}), 400
    
    # TODO: Integrate with Stripe API
    # For now, create a mock subscription
    subscription = Subscription(
        owner_id=owner.id,
        stripe_subscription_id=f"mock_sub_{owner.id}_{datetime.utcnow().timestamp()}",
        status="active",
        plan_price=199.0,
        current_period_start=datetime.utcnow(),
        current_period_end=datetime.utcnow() + timedelta(days=30),
    )
    db.session.add(subscription)
    
    # Record revenue
    analytics = Analytics(
        date=datetime.utcnow().date(),
        metric_type="subscription_revenue",
        amount=199.0,
        count=1,
        notes=f"Owner Pro subscription for owner {owner.id}",
    )
    db.session.add(analytics)
    
    try:
        db.session.commit()
        return jsonify({
            "success": True,
            "subscription": subscription.to_dict(),
            "message": "Subscription activated! You are now Owner Pro.",
        })
    except SQLAlchemyError:
        db.session.rollback()
        return jsonify({"error": "Failed to create subscription"}), 500


@app.route("/api/subscriptions/my", methods=["GET"])
@login_required
def my_subscription():
    """Get current user's subscription status."""
    owner = get_current_owner()
    if owner is None:
        return jsonify({"error": "Only owners have subscriptions."}), 403
    
    subscription = Subscription.query.filter_by(
        owner_id=owner.id,
        status="active"
    ).first()
    
    if subscription:
        return jsonify({
            "has_subscription": True,
            "subscription": subscription.to_dict(),
        })
    else:
        return jsonify({
            "has_subscription": False,
        })


# ============= REFERRAL & WALLET SYSTEM =============

@app.route("/api/referrals/my-code", methods=["GET"])
@login_required
def my_referral_code():
    """Get or create referral code for student."""
    student = get_current_student()
    if student is None:
        return jsonify({"error": "Only students can have referral codes."}), 403
    
    # Check if already has a code
    referral = Referral.query.filter_by(referrer_id=student.id).first()
    if not referral:
        # Generate unique code
        code = f"ROOM{student.id}{datetime.utcnow().timestamp():.0f}"[-10:]
        referral = Referral(
            referrer_id=student.id,
            referral_code=code,
            status="pending",
        )
        db.session.add(referral)
        db.session.commit()
    
    return jsonify({
        "referral_code": referral.referral_code,
        "total_referrals": Referral.query.filter_by(
            referrer_id=student.id,
            status="completed"
        ).count(),
    })


@app.route("/api/referrals/apply", methods=["POST"])
@login_required
def apply_referral():
    """Apply referral code during signup - gives ₹200 to both parties."""
    student = get_current_student()
    if student is None:
        return jsonify({"error": "Only students can use referrals."}), 403
    
    data = request.get_json()
    code = data.get("referral_code", "").strip()
    
    if not code:
        return jsonify({"error": "Referral code required."}), 400
    
    # Find referral
    referral = Referral.query.filter_by(referral_code=code).first()
    if not referral:
        return jsonify({"error": "Invalid referral code."}), 404
    
    if referral.referrer_id == student.id:
        return jsonify({"error": "Cannot use your own referral code."}), 400
    
    # Check if already used a referral
    existing = Referral.query.filter_by(referred_id=student.id).first()
    if existing:
        return jsonify({"error": "You have already used a referral code."}), 400
    
    # Mark as completed and credit wallets
    referral.referred_id = student.id
    referral.status = "completed"
    
    # Credit ₹200 to both parties
    referrer_wallet = Wallet.query.filter_by(student_id=referral.referrer_id).first()
    if not referrer_wallet:
        referrer_wallet = Wallet(student_id=referral.referrer_id, balance=0.0)
        db.session.add(referrer_wallet)
    
    referred_wallet = Wallet.query.filter_by(student_id=student.id).first()
    if not referred_wallet:
        referred_wallet = Wallet(student_id=student.id, balance=0.0)
        db.session.add(referred_wallet)
    
    referrer_wallet.balance += 200.0
    referred_wallet.balance += 200.0
    
    # Record transactions
    db.session.add(WalletTransaction(
        wallet_id=referrer_wallet.id,
        transaction_type="credit",
        amount=200.0,
        description="Referral reward",
        reference_id=f"ref_{referral.id}",
    ))
    
    db.session.add(WalletTransaction(
        wallet_id=referred_wallet.id,
        transaction_type="credit",
        amount=200.0,
        description="Referral signup bonus",
        reference_id=f"ref_{referral.id}",
    ))
    
    try:
        db.session.commit()
        return jsonify({
            "success": True,
            "message": "₹200 credited to your wallet!",
            "wallet_balance": referred_wallet.balance,
        })
    except SQLAlchemyError:
        db.session.rollback()
        return jsonify({"error": "Failed to apply referral"}), 500


@app.route("/api/wallet/balance", methods=["GET"])
@login_required
def wallet_balance():
    """Get wallet balance for student."""
    student = get_current_student()
    if student is None:
        return jsonify({"error": "Only students can have wallets."}), 403
    
    wallet = Wallet.query.filter_by(student_id=student.id).first()
    if not wallet:
        wallet = Wallet(student_id=student.id, balance=0.0)
        db.session.add(wallet)
        db.session.commit()
    
    return jsonify({
        "balance": wallet.balance,
        "student_id": student.id,
    })


@app.route("/api/wallet/transactions", methods=["GET"])
@login_required
def wallet_transactions():
    """Get wallet transaction history."""
    student = get_current_student()
    if student is None:
        return jsonify({"error": "Only students can have wallets."}), 403
    
    wallet = Wallet.query.filter_by(student_id=student.id).first()
    if not wallet:
        return jsonify({"transactions": []})
    
    transactions = WalletTransaction.query.filter_by(
        wallet_id=wallet.id
    ).order_by(WalletTransaction.created_at.desc()).limit(50).all()
    
    return jsonify({
        "transactions": [{
            "id": t.id,
            "type": t.transaction_type,
            "amount": t.amount,
            "description": t.description,
            "created_at": t.created_at.isoformat() if t.created_at else None,
        } for t in transactions]
    })


# ============= BOOKING SYSTEM (Razorpay) =============

@app.route("/api/bookings/create", methods=["POST"])
@login_required
def create_booking():
    """Create partial payment booking - ₹999."""
    student = get_current_student()
    if student is None:
        return jsonify({"error": "Only students can book rooms."}), 403
    
    data = request.get_json()
    room_id = data.get("room_id")
    
    room = Room.query.get(room_id)
    if not room:
        return jsonify({"error": "Room not found."}), 404
    
    if room.available_slots <= 0:
        return jsonify({"error": "No slots available."}), 400
    
    # Check if already booked this room
    existing = Booking.query.filter_by(
        student_id=student.id,
        room_id=room_id,
        booking_status__in=["pending", "confirmed"]
    ).first()
    
    if existing:
        return jsonify({"error": "You already have a booking for this room."}), 400
    
    # Create booking
    booking = Booking(
        student_id=student.id,
        room_id=room_id,
        booking_amount=999.0,
        payment_status="pending",
        booking_status="pending",
    )
    booking.calculate_platform_fee()  # 2% fee
    
    # TODO: Create Razorpay order
    # For now, mock order ID
    booking.razorpay_order_id = f"order_mock_{datetime.utcnow().timestamp()}"
    
    db.session.add(booking)
    
    try:
        db.session.commit()
        return jsonify({
            "success": True,
            "booking": {
                "id": booking.id,
                "amount": booking.booking_amount,
                "platform_fee": booking.platform_fee,
                "razorpay_order_id": booking.razorpay_order_id,
            },
            "message": "Booking created! Complete payment to confirm.",
        })
    except SQLAlchemyError:
        db.session.rollback()
        return jsonify({"error": "Failed to create booking"}), 500


@app.route("/api/bookings/<int:booking_id>/confirm", methods=["POST"])
@login_required
def confirm_booking(booking_id):
    """Confirm booking after successful payment."""
    student = get_current_student()
    if student is None:
        return jsonify({"error": "Unauthorized"}), 403
    
    booking = Booking.query.get_or_404(booking_id)
    if booking.student_id != student.id:
        return jsonify({"error": "Not your booking"}), 403
    
    data = request.get_json()
    payment_id = data.get("razorpay_payment_id")
    
    # TODO: Verify payment with Razorpay
    # For now, just mark as completed
    booking.razorpay_payment_id = payment_id
    booking.payment_status = "completed"
    booking.booking_status = "confirmed"
    
    # Update room occupancy
    room = booking.room
    room.capacity_occupied += 1
    
    # Record revenue
    analytics = Analytics(
        date=datetime.utcnow().date(),
        metric_type="booking_fee",
        amount=booking.platform_fee,
        count=1,
        notes=f"Booking fee for room {room.id}",
    )
    db.session.add(analytics)
    
    # TODO: Send SMS/Email via Twilio
    booking.notification_sent = True
    
    try:
        db.session.commit()
        return jsonify({
            "success": True,
            "message": "Booking confirmed! You will receive details via SMS/Email.",
        })
    except SQLAlchemyError:
        db.session.rollback()
        return jsonify({"error": "Failed to confirm booking"}), 500


@app.route("/api/bookings/my", methods=["GET"])
@login_required
def my_bookings():
    """Get current student's bookings."""
    student = get_current_student()
    if student is None:
        return jsonify({"error": "Only students can have bookings."}), 403
    
    bookings = Booking.query.filter_by(student_id=student.id).order_by(
        Booking.created_at.desc()
    ).all()
    
    return jsonify({
        "bookings": [{
            "id": b.id,
            "room": b.room.to_dict() if b.room else None,
            "amount": b.booking_amount,
            "payment_status": b.payment_status,
            "booking_status": b.booking_status,
            "created_at": b.created_at.isoformat() if b.created_at else None,
        } for b in bookings]
    })


# ============= MESS MENU CALENDAR =============

@app.route("/api/mess-menu/<int:room_id>", methods=["GET"])
def get_mess_menu(room_id):
    """Get weekly mess menu for a room."""
    menus = MessMenu.query.filter_by(room_id=room_id).all()
    
    menu_by_day = {}
    for menu in menus:
        if menu.day_of_week not in menu_by_day:
            menu_by_day[menu.day_of_week] = {}
        menu_by_day[menu.day_of_week][menu.meal_type] = {
            "text": menu.menu_text,
            "image": url_for("static", filename=f"uploads/{menu.menu_image}") if menu.menu_image else None,
        }
    
    return jsonify({"menu": menu_by_day})


@app.route("/api/mess-menu/add", methods=["POST"])
@login_required
def add_mess_menu():
    """Add mess menu item (owners only)."""
    owner = get_current_owner()
    if owner is None:
        return jsonify({"error": "Only owners can add mess menus."}), 403
    
    data = request.form
    room_id = data.get("room_id")
    

    
    room = Room.query.filter_by(id=room_id, owner_id=owner.id).first()
    if not room:
        return jsonify({"error": "Room not found or not yours."}), 404
    
    # Handle image upload
    image_filename = None
    if "menu_image" in request.files:
        file = request.files["menu_image"]
        if file.filename:
            # Save to uploads folder
            filename = f"menu_{room_id}_{datetime.utcnow().timestamp()}.jpg"
            file.save(os.path.join(app.static_folder, "uploads", filename))
            image_filename = filename
    
    menu = MessMenu(
        room_id=room_id,
        day_of_week=data.get("day_of_week"),
        meal_type=data.get("meal_type"),
        menu_text=data.get("menu_text"),
        menu_image=image_filename,
    )
    db.session.add(menu)
    
    try:
        db.session.commit()
        return jsonify({"success": True, "message": "Menu added!"})
    except SQLAlchemyError:
        db.session.rollback()
        return jsonify({"error": "Failed to add menu"}), 500


# ============= SAFETY AUDIT SCORING =============

@app.route("/api/safety-audit/<int:room_id>", methods=["GET"])
def get_safety_audit(room_id):
    """Get safety audit score for a room."""
    audit = SafetyAudit.query.filter_by(room_id=room_id).first()
    
    if not audit:
        return jsonify({"score": 0, "details": {}})
    
    return jsonify({
        "score": audit.total_score,
        "details": {
            "fire_extinguisher": audit.fire_extinguisher,
            "emergency_exit": audit.emergency_exit,
            "first_aid_kit": audit.first_aid_kit,
            "cctv_coverage": audit.cctv_coverage,
            "security_guard": audit.security_guard,
            "smoke_detector": audit.smoke_detector,
            "well_lit_area": audit.well_lit_area,
            "gated_community": audit.gated_community,
            "women_friendly": audit.women_friendly,
            "police_verification": audit.police_verification,
        }
    })


@app.route("/api/safety-audit/update", methods=["POST"])
@login_required
def update_safety_audit():
    """Update safety audit for room (owners only)."""
    owner = get_current_owner()
    if owner is None:
        return jsonify({"error": "Only owners can update safety audits."}), 403
    
    data = request.get_json()
    room_id = data.get("room_id")
    
    room = Room.query.filter_by(id=room_id, owner_id=owner.id).first()
    if not room:
        return jsonify({"error": "Room not found or not yours."}), 404
    
    audit = SafetyAudit.query.filter_by(room_id=room_id).first()
    if not audit:
        audit = SafetyAudit(room_id=room_id)
        db.session.add(audit)
    
    # Update all fields
    audit.fire_extinguisher = data.get("fire_extinguisher", False)
    audit.emergency_exit = data.get("emergency_exit", False)
    audit.first_aid_kit = data.get("first_aid_kit", False)
    audit.cctv_coverage = data.get("cctv_coverage", False)
    audit.security_guard = data.get("security_guard", False)
    audit.smoke_detector = data.get("smoke_detector", False)
    audit.well_lit_area = data.get("well_lit_area", False)
    audit.gated_community = data.get("gated_community", False)
    audit.women_friendly = data.get("women_friendly", False)
    audit.police_verification = data.get("police_verification", False)
    
    audit.calculate_score()
    
    try:
        db.session.commit()
        return jsonify({
            "success": True,
            "score": audit.total_score,
            "message": f"Safety score: {audit.total_score}/10",
        })
    except SQLAlchemyError:
        db.session.rollback()
        return jsonify({"error": "Failed to update safety audit"}), 500


# ============= ROOMMATE MATCHING =============

@app.route("/api/profile-tags/my", methods=["GET"])
@login_required
def my_profile_tags():
    """Get current student's profile tags."""

    student = get_current_student()
    if student is None:
        return jsonify({"error": "Only students can have profile tags."}), 403
    
    tags = ProfileTag.query.filter_by(student_id=student.id).all()

    return jsonify({"tags": [t.tag for t in tags]})


@app.route("/api/profile-tags/update", methods=["POST"])
@login_required
def update_profile_tags():
    """Update profile tags for roommate matching."""
    student = get_current_student()
    if student is None:
        return jsonify({"error": "Only students can update tags."}), 403
    
    data = request.get_json()
    new_tags = data.get("tags", [])
    
    # Delete existing tags
    ProfileTag.query.filter_by(student_id=student.id).delete()
    
    # Add new tags
    for tag in new_tags:
        db.session.add(ProfileTag(student_id=student.id, tag=tag))
    
    try:
        db.session.commit()
        return jsonify({"success": True, "message": "Profile updated!"})

    except SQLAlchemyError:
        db.session.rollback()
        return jsonify({"error": "Failed to update tags"}), 500


@app.route("/api/roommate-match", methods=["GET"])
@login_required
def roommate_match():
    """Find compatible roommates based on profile tags."""
    student = get_current_student()
    if student is None:
        return jsonify({"error": "Only students can find roommates."}), 403
    
    # Get current student's tags
    my_tags = [t.tag for t in ProfileTag.query.filter_by(student_id=student.id).all()]
    
    if not my_tags:
        return jsonify({
            "matches": [],
            "message": "Update your profile tags to find compatible roommates!",
        })
    
    # Find other students with matching tags
    matches = db.session.query(
        Student,
        func.count(ProfileTag.tag).label("match_count")
    ).join(
        ProfileTag, Student.id == ProfileTag.student_id
    ).filter(
        ProfileTag.tag.in_(my_tags),
        Student.id != student.id
    ).group_by(
        Student.id
    ).order_by(
        func.count(ProfileTag.tag).desc()
    ).limit(10).all()
    
    return jsonify({
        "matches": [{
            "id": s.id,
            "name": s.name,
            "college": s.college,
            "budget": s.budget,
            "lifestyle": s.lifestyle,
            "compatibility_score": round((match_count / len(my_tags)) * 100),
            "matching_tags": match_count,
        } for s, match_count in matches]
    })


@app.route("/healthz")
def healthcheck():
    status = {
        "authenticated": current_user.is_authenticated,
        "rooms": Room.query.count(),
    }
    return jsonify(status)


@app.route("/api/chat", methods=["POST"])
def chat_api():
    """AI Chatbot API endpoint."""
    data = request.get_json()
    user_message = data.get("message", "")
    
    if not user_message:
        return jsonify({"error": "No message provided"}), 400
        
    response = chatbot.get_response(user_message)
    return jsonify({"response": response})

# ---------------------------------------------------------------------------
# AI Agent Data Providers
# ---------------------------------------------------------------------------
def get_rooms_for_chat(query_text):
    """
    Retrieves relevant rooms for the chatbot context based on user query.
    This is a simple heuristic search to feed the RAG system.
    """
    try:
        query_text = query_text.lower()
        base_query = Room.query.filter(Room.verified == True)
        
        # 1. Location Filter
        # Get all unique locations to check against query
        # In production, use a proper NER or search engine
        locations = db.session.query(Room.location).distinct().all()
        found_location = False
        for (loc,) in locations:
            if loc and loc.lower() in query_text:
                base_query = base_query.filter(Room.location.ilike(f"%{loc}%"))
                found_location = True
                break
        
        # 2. Price Filter (Basic regex)
        import re
        # Look for "under 5000", "below 10000", "< 8000"
        price_match = re.search(r'(under|below|less than|<)\s?(\d+)', query_text)
        if price_match:
            try:
                max_price = int(price_match.group(2))
                base_query = base_query.filter(Room.price <= max_price)
            except:
                pass
                
        # 3. Property Type
        if 'hostel' in query_text:
            base_query = base_query.filter(Room.property_type == 'hostel')
        elif 'flat' in query_text or 'apartment' in query_text:
            base_query = base_query.filter(Room.property_type == 'flat')
        elif 'pg' in query_text:
            base_query = base_query.filter(Room.property_type == 'pg')

        # Limit results for context window
        rooms = base_query.limit(5).all()
        return [r.to_dict() for r in rooms]
    except Exception as e:
        app.logger.error(f"Chatbot room provider error: {e}")
        return []

# Register the provider
chatbot.set_room_provider(get_rooms_for_chat)


@app.route("/api/news")
def get_news():
    """Get latest college/education news."""
    try:
        limit = request.args.get('limit', 5, type=int)
        news = news_service.get_latest_news(limit=limit)
        return jsonify({"success": True, "news": news})
    except Exception as e:
        app.logger.error(f"News API error: {e}")
        return jsonify({"success": False, "error": str(e)}), 500

if __name__ == "__main__":
    # Check for production mode flag or environment variable
    if os.environ.get("FLASK_ENV") == "production":
        from waitress import serve
        app.logger.info("Starting production server with Waitress...")
        serve(app, host="0.0.0.0", port=8080)
    else:
        app.logger.info("Starting development server...")
        app.run(debug=True)
