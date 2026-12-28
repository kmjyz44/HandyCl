from fastapi import FastAPI, APIRouter, HTTPException, Request, Response, Header, Depends, Query, Body
from fastapi.responses import JSONResponse, StreamingResponse, HTMLResponse
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
import os
import logging
from pathlib import Path
from pydantic import BaseModel, Field, EmailStr
from typing import List, Optional, Dict, Any, Union, Tuple
import uuid
import hashlib
from datetime import datetime, timezone, timedelta
import bcrypt
from enum import Enum
import httpx
from telegram import Bot
from telegram.constants import ParseMode
import asyncio
import json
import re
from bson import ObjectId

# Web push (best-effort import — never block server boot if missing)
try:
    from pywebpush import webpush, WebPushException
    _PUSH_AVAILABLE = True
except ImportError:
    _PUSH_AVAILABLE = False
    webpush = None
    WebPushException = Exception

ROOT_DIR = Path(__file__).parent


import time as _time


def clean_bson(obj):
    """Recursively convert BSON types (ObjectId, datetime) to JSON-serializable Python types."""
    if isinstance(obj, ObjectId):
        return str(obj)
    if isinstance(obj, datetime):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {k: clean_bson(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [clean_bson(i) for i in obj]
    return obj
load_dotenv(ROOT_DIR / '.env')

# MongoDB connection
mongo_url = os.environ['MONGO_URL']
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ['DB_NAME']]

# Create the main app without a prefix
app = FastAPI()

# Create a router with the /api prefix
api_router = APIRouter(prefix="/api")

# Enums
class UserRole(str, Enum):
    CLIENT = "client"
    PROVIDER = "provider"
    ADMIN = "admin"
    MODERATOR = "moderator"
    SUPPORT = "support"

class BookingStatus(str, Enum):
    DRAFT = "draft"
    POSTED = "posted"  # Task posted, waiting for tasker
    OFFERING = "offering"  # Taskers sending offers
    PENDING_ACCEPTANCE = "pending_acceptance"  # Assigned to a specific tasker awaiting their Accept/Decline
    DECLINED = "declined"  # Tasker declined; client must reassign
    ASSIGNED = "assigned"  # Tasker explicitly accepted
    HOLD_PLACED = "hold_placed"  # Payment hold successful
    ON_THE_WAY = "on_the_way"  # Tasker on the way
    STARTED = "started"  # Job started
    COMPLETED_PENDING_PAYMENT = "completed_pending_payment"
    PAID = "paid"
    CANCELLED_BY_CLIENT = "cancelled_by_client"
    CANCELLED_BY_TASKER = "cancelled_by_tasker"
    DISPUTE = "dispute"

class TaskStatus(str, Enum):
    DRAFT = "draft"
    POSTED = "posted"
    OFFERING = "offering"
    PENDING_ACCEPTANCE = "pending_acceptance"
    DECLINED = "declined"
    ASSIGNED = "assigned"
    HOLD_PLACED = "hold_placed"
    ON_THE_WAY = "on_the_way"
    STARTED = "started"
    COMPLETED_PENDING_PAYMENT = "completed_pending_payment"
    PAID = "paid"
    CANCELLED_BY_CLIENT = "cancelled_by_client"
    CANCELLED_BY_TASKER = "cancelled_by_tasker"
    DISPUTE = "dispute"

class OfferStatus(str, Enum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    DECLINED = "declined"
    WITHDRAWN = "withdrawn"

# ==================== NEW ENUMS AS PER SPECIFICATION ====================

class VerificationStatus(str, Enum):
    NOT_SUBMITTED = "not_submitted"
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"

class DocumentType(str, Enum):
    ID_CARD = "id_card"
    PASSPORT = "passport"
    DRIVERS_LICENSE = "drivers_license"
    INSURANCE = "insurance"
    CERTIFICATE = "certificate"
    BACKGROUND_CHECK = "background_check"
    W9_TAX = "w9_tax"

class BadgeType(str, Enum):
    VERIFIED = "verified"
    TOP_RATED = "top_rated"
    ELITE = "elite"
    NEW = "new"
    FAST_RESPONDER = "fast_responder"
    BACKGROUND_CHECKED = "background_checked"

class PayoutStatus(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    ON_HOLD = "on_hold"

class RefundStatus(str, Enum):
    REQUESTED = "requested"
    APPROVED = "approved"
    PROCESSING = "processing"
    COMPLETED = "completed"
    REJECTED = "rejected"

class CommissionType(str, Enum):
    PERCENTAGE = "percentage"
    FIXED = "fixed"

class ServiceCategory(str, Enum):
    HANDYMAN_PLUMBING = "handyman_plumbing"
    HANDYMAN_ELECTRICAL = "handyman_electrical"
    HANDYMAN_CARPENTRY = "handyman_carpentry"
    HANDYMAN_PAINTING = "handyman_painting"
    HANDYMAN_ASSEMBLY = "handyman_assembly"
    HANDYMAN_MOUNTING = "handyman_mounting"
    CLEANING_REGULAR = "cleaning_regular"
    CLEANING_DEEP = "cleaning_deep"
    CLEANING_MOVE_OUT = "cleaning_move_out"
    CLEANING_OFFICE = "cleaning_office"
    MOVING_LOCAL = "moving_local"
    MOVING_LONG = "moving_long"
    DELIVERY = "delivery"
    GARDENING = "gardening"
    OTHER = "other"

# Models
class User(BaseModel):
    user_id: str
    email: EmailStr
    name: str
    role: UserRole
    phone: Optional[str] = None
    picture: Optional[str] = None
    google_id: Optional[str] = None
    password_hash: Optional[str] = None
    telegram_chat_id: Optional[str] = None
    fcm_token: Optional[str] = None
    # Per-user notification channel switches. Missing key = enabled (opt-out model).
    notification_prefs: Optional[Dict[str, bool]] = None
    is_blocked: bool = False
    hidden_from_clients: bool = False  # Admin can hide executor from client listing
    blocked_until: Optional[datetime] = None
    blocked_reason: Optional[str] = None
    blocked_by: Optional[str] = None
    # Location
    address: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    # Stripe
    stripe_customer_id: Optional[str] = None
    stripe_connect_account_id: Optional[str] = None  # For taskers
    # Client saved data
    payment_methods: Optional[List[dict]] = []
    saved_addresses: Optional[List[dict]] = []
    email_verified: bool = False
    phone_verified: bool = False
    # Stripe Identity (KYC) — provider identity verification
    identity_verified: bool = False
    identity_status: str = "unverified"  # unverified, processing, requires_input, verified
    identity_verified_at: Optional[datetime] = None
    identity_verified_name: Optional[str] = None  # name read from the verified government ID
    identity_verified_method: Optional[str] = None  # stripe | admin_manual
    identity_last_error: Optional[dict] = None
    stripe_verification_session_id: Optional[str] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class UserRegister(BaseModel):
    email: EmailStr
    password: str
    name: str
    role: UserRole
    phone: Optional[str] = None
    accepted_terms: Optional[bool] = False
    accepted_provider_agreement: Optional[bool] = False
    referral_code: Optional[str] = None

class UserLogin(BaseModel):
    email: EmailStr
    password: str

class Service(BaseModel):
    service_id: str
    name: str
    category: ServiceCategory
    description: str
    price: float
    duration: int  # minutes
    image: Optional[str] = None  # base64
    available: bool = True
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class ServiceCreate(BaseModel):
    name: str
    category: ServiceCategory
    description: str
    price: float
    duration: int
    image: Optional[str] = None
    available: bool = True

class Booking(BaseModel):
    booking_id: str
    client_id: str
    service_id: Optional[str] = None
    # Accept any string — admin-defined categories use custom IDs.
    category: Optional[str] = None
    provider_id: Optional[str] = None
    title: str
    description: str
    date: Optional[str] = None
    time: Optional[str] = None
    address: str
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    notes: Optional[str] = None
    problem_description: Optional[str] = None
    problem_photos: Optional[List[str]] = None  # Array of base64 images
    status: BookingStatus = BookingStatus.DRAFT
    # Pricing
    estimated_price: Optional[float] = None
    hourly_rate: Optional[float] = None
    estimated_hours: Optional[float] = None
    final_price: Optional[float] = None
    tip_amount: Optional[float] = None
    materials_cost: Optional[float] = None
    platform_fee: Optional[float] = None
    total_price: float = 0
    # Payment
    payment_status: str = "pending"
    payment_intent_id: Optional[str] = None  # Stripe PaymentIntent
    payment_hold_placed: bool = False
    payment_captured: bool = False
    # Timing
    actual_start_time: Optional[datetime] = None
    actual_end_time: Optional[datetime] = None
    actual_hours: Optional[float] = None
    # Offers mode
    allow_offers: bool = False
    offers_count: int = 0
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class BookingCreate(BaseModel):
    service_id: Optional[str] = None
    # Accept any string — modern admin-created categories use custom IDs
    # like 'assembly', 'cleaning' (not the legacy ServiceCategory enum).
    category: Optional[str] = None
    title: str
    description: str
    date: Optional[str] = None
    time: Optional[str] = None
    address: str
    city: Optional[str] = None
    state: Optional[str] = None
    unit: Optional[str] = None
    zip: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    notes: Optional[str] = None
    problem_description: Optional[str] = None
    problem_photos: Optional[List[str]] = None
    estimated_hours: Optional[float] = None
    allow_offers: bool = False
    provider_id: Optional[str] = None
    provider_hourly_rate: Optional[float] = None
    urgency: Optional[str] = None
    problem_type: Optional[str] = None
    tools_needed: Optional[bool] = False
    flexible_date: Optional[bool] = False
    preferred_time_range: Optional[str] = None
    promo_code: Optional[str] = None
    total_price: Optional[float] = None

# Offer model - when taskers send offers for a task
class Offer(BaseModel):
    offer_id: str
    booking_id: str
    tasker_id: str
    proposed_price: float
    proposed_hours: Optional[float] = None
    message: Optional[str] = None
    status: OfferStatus = OfferStatus.PENDING
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class OfferCreate(BaseModel):
    booking_id: str
    proposed_price: float
    proposed_hours: Optional[float] = None
    message: Optional[str] = None

class Task(BaseModel):
    task_id: str
    booking_id: Optional[str] = None
    client_id: str
    provider_id: Optional[str] = None
    title: str
    description: str
    category: Optional[ServiceCategory] = None
    status: TaskStatus = TaskStatus.DRAFT
    # Assignment
    assigned_by: Optional[str] = None  # admin user_id if admin assigned
    assigned_at: Optional[datetime] = None
    # Location
    address: str
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    # Timing
    scheduled_date: Optional[str] = None
    scheduled_time: Optional[str] = None
    actual_start_time: Optional[datetime] = None
    actual_end_time: Optional[datetime] = None
    actual_hours: Optional[float] = None
    # Pricing
    estimated_price: Optional[float] = None
    hourly_rate: Optional[float] = None
    final_price: Optional[float] = None
    materials_cost: Optional[float] = None
    tip_amount: Optional[float] = None
    platform_fee: Optional[float] = None
    # Payment
    payment_intent_id: Optional[str] = None
    payment_hold_placed: bool = False
    payment_captured: bool = False
    # Content
    photos: Optional[List[str]] = None
    notes: Optional[str] = None
    provider_notes: Optional[str] = None
    completion_photos: Optional[List[str]] = None
    # Offers
    allow_offers: bool = False
    selected_offer_id: Optional[str] = None
    # Timestamps
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    completed_at: Optional[datetime] = None

class TaskCreate(BaseModel):
    provider_id: str
    title: str
    description: str
    booking_id: Optional[str] = None
    client_id: Optional[str] = None
    due_date: Optional[str] = None
    due_time: Optional[str] = None
    address: Optional[str] = None
    custom_price: Optional[float] = None

class TaskUpdate(BaseModel):
    status: Optional[TaskStatus] = None
    due_date: Optional[str] = None
    due_time: Optional[str] = None
    custom_price: Optional[float] = None
    notes: Optional[str] = None
    provider_comments: Optional[str] = None
    actual_hours: Optional[float] = None
    expenses: Optional[float] = None
    start_time: Optional[str] = None
    end_time: Optional[str] = None

class TaskComplete(BaseModel):
    actual_hours: Optional[float] = None   # auto-calculated if omitted
    expenses: Optional[float] = None
    materials_cost: Optional[float] = None
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    provider_comments: Optional[str] = None
    provider_notes: Optional[str] = None   # alias for provider_comments
    create_followup: Optional[bool] = False  # "task not completed" — clone as a new Accepted task
    followup_date: Optional[str] = None      # optional scheduled date for the follow-up visit
    followup_time: Optional[str] = None      # optional scheduled time for the follow-up visit

class Message(BaseModel):
    message_id: str
    from_user_id: str
    to_user_id: str
    booking_id: Optional[str] = None
    text: str = ""
    image_url: Optional[str] = None  # base64 data URI or URL
    read: bool = False
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class MessageCreate(BaseModel):
    to_user_id: Optional[str] = None
    text: str = ""
    booking_id: Optional[str] = None
    image_url: Optional[str] = None  # base64 data URI or URL

class Review(BaseModel):
    review_id: str
    booking_id: str
    client_id: str
    provider_id: str
    rating: int  # 1-5
    comment: Optional[str] = None
    tip_amount: Optional[float] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
class ReviewCreate(BaseModel):
    booking_id: str
    rating: int
    comment: Optional[str] = None
    tip_amount: Optional[float] = None

class ReviewUpdate(BaseModel):
    rating: Optional[int] = None
    comment: Optional[str] = None

class ExecutorProfile(BaseModel):
    profile_id: str
    user_id: str
    bio: Optional[str] = None
    skills: List[Union[str, Dict[str, Any]]] = []
    experience_years: Optional[int] = None
    hourly_rate: Optional[float] = None
    # Service pricing options
    fixed_price_packages: List[Dict[str, Any]] = []  # [{name, price, description}]
    minimum_order: Optional[float] = None
    minimum_hours: float = 1.0  # min billable hours; provider may raise to 1.5 / 2
    travel_fee: Optional[float] = None
    emergency_fee_percent: Optional[float] = None
    # Portfolio & media
    portfolio_photos: List[str] = []  # base64 images
    certifications: List[str] = []
    languages: List[str] = []
    tools_equipment: List[str] = []  # Tools/equipment tasker has
    # Availability
    availability: Optional[str] = None
    buffer_time_minutes: int = 30  # Time between jobs
    # Coverage area
    service_zones: List[str] = []  # Areas/districts where provider works
    service_radius_km: Optional[float] = None  # Service radius in km
    service_cities: List[str] = []
    service_zip_codes: List[str] = []
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    # Verification status
    verification_status: str = "not_submitted"  # not_submitted, pending, approved, rejected
    is_verified: bool = False
    is_background_checked: bool = False
    # Stats
    acceptance_rate: float = 100.0
    response_time_minutes: Optional[int] = None
    total_jobs_completed: int = 0
    cancellation_count: int = 0
    # Badges
    badges: List[str] = []  # List of badge types
    # Timestamps
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class ExecutorProfileCreate(BaseModel):
    bio: Optional[str] = None
    skills: List[Union[str, Dict[str, Any]]] = []
    experience_years: Optional[int] = None
    hourly_rate: Optional[float] = None
    fixed_price_packages: List[Dict[str, Any]] = []
    minimum_order: Optional[float] = None
    minimum_hours: Optional[float] = None
    travel_fee: Optional[float] = None
    emergency_fee_percent: Optional[float] = None
    portfolio_photos: List[str] = []
    certifications: List[str] = []
    languages: List[str] = []
    tools_equipment: List[str] = []
    availability: Optional[str] = None
    buffer_time_minutes: int = 30
    service_zones: List[str] = []
    service_radius_km: Optional[float] = None
    service_cities: List[str] = []
    service_zip_codes: List[str] = []
    latitude: Optional[float] = None
    longitude: Optional[float] = None
class ExecutorProfileUpdate(BaseModel):
    bio: Optional[str] = None
    # Skills can be plain strings (legacy) or rich objects {id, category_id, name, hourly_rate, status}
    skills: Optional[List[Union[str, Dict[str, Any]]]] = None
    experience_years: Optional[int] = None
    hourly_rate: Optional[float] = None
    fixed_price_packages: Optional[List[Dict[str, Any]]] = None
    minimum_order: Optional[float] = None
    minimum_hours: Optional[float] = None
    travel_fee: Optional[float] = None
    emergency_fee_percent: Optional[float] = None
    portfolio_photos: Optional[List[str]] = None
    certifications: Optional[List[str]] = None
    languages: Optional[List[str]] = None
    tools_equipment: Optional[List[str]] = None
    availability: Optional[str] = None
    buffer_time_minutes: Optional[int] = None
    service_zones: Optional[List[str]] = None
    service_radius_km: Optional[float] = None
    service_cities: Optional[List[str]] = None
    service_zip_codes: Optional[List[str]] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
# ==================== VERIFICATION & DOCUMENTS ====================

class TaskerDocument(BaseModel):
    document_id: str
    user_id: str
    document_type: str  # id_card, passport, insurance, certificate, etc.
    file_url: Optional[str] = None  # URL or base64
    file_data: Optional[str] = None  # base64 data
    status: str = "pending"  # pending, approved, rejected, expired
    expiry_date: Optional[datetime] = None
    verified_by: Optional[str] = None
    verified_at: Optional[datetime] = None
    rejection_reason: Optional[str] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class TaskerDocumentCreate(BaseModel):
    document_type: str
    file_data: str  # base64
    expiry_date: Optional[str] = None

class TaskerBadge(BaseModel):
    badge_id: str
    user_id: str
    badge_type: str  # verified, top_rated, elite, etc.
    awarded_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    awarded_by: Optional[str] = None  # admin user_id
    expires_at: Optional[datetime] = None
    is_active: bool = True

class TaskerBadgeCreate(BaseModel):
    user_id: str
    badge_type: str
    expires_at: Optional[str] = None

# ==================== COMMISSION CONFIGURATION ====================

class CommissionRule(BaseModel):
    rule_id: str
    name: str
    commission_type: str = "percentage"  # percentage or fixed
    commission_value: float  # % or fixed amount
    # Scope - which rule applies
    is_global: bool = False
    category: Optional[str] = None
    subcategory: Optional[str] = None
    city: Optional[str] = None
    campaign_id: Optional[str] = None
    tasker_tier: Optional[str] = None  # new, standard, elite
    # Priority (higher = more specific)
    priority: int = 0
    is_active: bool = True
    valid_from: Optional[datetime] = None
    valid_until: Optional[datetime] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class CommissionRuleCreate(BaseModel):
    name: str
    commission_type: str = "percentage"
    commission_value: float
    is_global: bool = False
    category: Optional[str] = None
    subcategory: Optional[str] = None
    city: Optional[str] = None
    campaign_id: Optional[str] = None
    tasker_tier: Optional[str] = None
    priority: int = 0
    valid_from: Optional[str] = None
    valid_until: Optional[str] = None

# ==================== PAYOUT SYSTEM ====================

class PayoutAccount(BaseModel):
    account_id: str
    user_id: str
    account_type: str = "bank"  # bank, card, stripe_connect
    # Common
    account_holder_name: Optional[str] = None
    # Bank fields
    bank_name: Optional[str] = None
    account_number_last4: Optional[str] = None
    routing_number: Optional[str] = None
    # Debit card fields
    card_brand: Optional[str] = None  # visa, mastercard, amex, discover
    card_last4: Optional[str] = None
    card_exp_month: Optional[int] = None
    card_exp_year: Optional[int] = None
    stripe_account_id: Optional[str] = None
    stripe_external_account_id: Optional[str] = None
    is_default: bool = True
    is_verified: bool = False
    verification_status: str = "pending"  # pending, verified, failed
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class PayoutAccountCreate(BaseModel):
    account_type: str = "bank"  # bank or card
    account_holder_name: Optional[str] = None
    # Bank
    bank_name: Optional[str] = None
    account_number: Optional[str] = None
    routing_number: Optional[str] = None
    # Card
    card_number: Optional[str] = None
    card_exp_month: Optional[int] = None
    card_exp_year: Optional[int] = None
    card_cvc: Optional[str] = None

class Payout(BaseModel):
    payout_id: str
    user_id: str
    payout_account_id: str
    amount: float
    currency: str = "USD"
    status: str = "pending"  # pending, processing, completed, failed, on_hold
    job_ids: List[str] = []  # Related job/task IDs
    commission_deducted: float = 0
    net_amount: float = 0
    scheduled_date: Optional[datetime] = None
    processed_at: Optional[datetime] = None
    failure_reason: Optional[str] = None
    stripe_payout_id: Optional[str] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class PayoutCreate(BaseModel):
    user_id: str
    amount: float
    job_ids: List[str] = []

# ==================== REFUND SYSTEM ====================

class Refund(BaseModel):
    refund_id: str
    booking_id: str
    user_id: str  # Who requested
    amount: float
    reason: str
    status: str = "requested"  # requested, approved, processing, completed, rejected
    approved_by: Optional[str] = None
    approved_at: Optional[datetime] = None
    processed_at: Optional[datetime] = None
    rejection_reason: Optional[str] = None
    stripe_refund_id: Optional[str] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class RefundCreate(BaseModel):
    booking_id: str
    amount: float
    reason: str

# ==================== JOB STATUS HISTORY ====================

class JobStatusHistory(BaseModel):
    history_id: str
    job_id: str  # task_id or booking_id
    job_type: str = "task"  # task or booking
    old_status: Optional[str] = None
    new_status: str
    changed_by: str  # user_id
    change_reason: Optional[str] = None
    metadata: Dict[str, Any] = {}
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

# ==================== INVOICE SYSTEM ====================

class Invoice(BaseModel):
    invoice_id: str
    booking_id: str
    client_id: str
    tasker_id: str
    # Breakdown
    base_price: float
    platform_commission: float
    service_fee: float
    tax_amount: float = 0
    tip_amount: float = 0
    discount_amount: float = 0
    total_amount: float
    # Payment info
    payment_status: str = "pending"
    payment_method: Optional[str] = None
    paid_at: Optional[datetime] = None
    # Invoice details
    invoice_number: str
    invoice_date: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    due_date: Optional[datetime] = None
    notes: Optional[str] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class AvailabilitySlot(BaseModel):
    slot_id: str
    user_id: str  # executor user_id
    day_of_week: int  # 0=Monday, 6=Sunday
    specific_date: Optional[str] = None  # ISO date "YYYY-MM-DD" → one-off (not recurring)
    start_time: str  # HH:MM format
    end_time: str  # HH:MM format
    location: Optional[str] = None
    is_active: bool = True
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class AvailabilitySlotCreate(BaseModel):
    day_of_week: int
    specific_date: Optional[str] = None
    start_time: str
    end_time: str
    location: Optional[str] = None

class AvailabilitySlotUpdate(BaseModel):
    day_of_week: Optional[int] = None
    specific_date: Optional[str] = None
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    location: Optional[str] = None
    is_active: Optional[bool] = None

class Settings(BaseModel):
    setting_id: str = "app_settings"
    # API Keys
    stripe_api_key: Optional[str] = None
    stripe_webhook_secret: Optional[str] = None
    telegram_bot_token: Optional[str] = None
    ai_enabled: bool = False


    # ===== CLIENT SETTINGS =====
    allow_client_executor_selection: bool = True  # Client can choose tasker
    show_executor_ratings_to_client: bool = True  # Show ratings
    allow_client_reviews: bool = True  # Can leave reviews
    show_executor_phone_to_client: bool = False  # Show tasker phone
    show_pricing_to_client: bool = True  # Show prices
    allow_offers_mode: bool = True  # Allow "Get Offers" option
    show_tasker_location: bool = True  # Show tasker location on map

    # ===== TASKER/EXECUTOR SETTINGS =====
    show_client_phone_to_executor: bool = True  # Show client phone
    allow_executor_price_change: bool = True  # Can propose different price
    show_task_address_to_executor: bool = True  # Show address before accept
    allow_tasker_decline: bool = True  # Can decline tasks
    show_client_name_before_accept: bool = True  # Show client name

    # ===== PAYMENT SETTINGS =====
    enable_stripe_payments: bool = False  # Enable Stripe
    use_payment_hold: bool = False  # Use hold/capture vs direct charge
    enable_tips: bool = True  # Allow tips
    min_tip_amount: float = 1.0
    max_tip_percent: float = 30.0
    enable_stripe_connect: bool = False  # Tasker payouts via Connect
    instant_payout_enabled: bool = False  # Instant payouts
    payout_delay_days: int = 3  # Days before payout

    # ===== COMMISSION & FEES =====
    apply_admin_commission: bool = True
    admin_commission_percentage: float = 15.0  # Platform fee %
    fixed_booking_fee: float = 0.0  # Fixed fee per booking
    minimum_task_price: float = 20.0
    cancellation_fee_percent: float = 10.0  # Cancellation penalty

    # ===== MATCHING SETTINGS =====
    default_search_radius_km: float = 25.0
    max_search_radius_km: float = 100.0
    enable_geo_matching: bool = True
    priority_verified_taskers: bool = True
    show_tasker_distance: bool = True

    # ===== DISPLAY SETTINGS =====
    default_language: str = "en"  # en, es, uk
    currency: str = "USD"
    currency_symbol: str = "$"
    date_format: str = "DD.MM.YYYY"
    time_format: str = "24h"  # 12h or 24h

    # ===== LANGUAGE SETTINGS =====
    available_languages: List[str] = ["en", "es", "uk"]
    enable_geolocation_language: bool = False

    # ===== PAYMENT METHODS =====
    payment_methods_enabled: Dict[str, bool] = {"stripe": False, "zelle": False, "venmo": False}
    stripe_public_key: Optional[str] = None
    stripe_secret_key: Optional[str] = None
    zelle_instructions: Optional[str] = None
    venmo_instructions: Optional[str] = None

    # ===== FIREBASE PUSH =====
    firebase_server_key: Optional[str] = None
    firebase_project_id: Optional[str] = None

    # ===== MODERATION =====
    require_profile_approval: bool = False
    require_id_verification: bool = False
    auto_approve_taskers: bool = True
    enable_dispute_system: bool = True

    # ===== NOTIFICATIONS =====
    send_email_notifications: bool = True
    send_push_notifications: bool = True
    send_sms_notifications: bool = False

    # ===== EXECUTOR LISTING SETTINGS (Admin controls) =====
    executor_listing_sort: str = "recommended"
    executor_min_rating: float = 0.0
    executor_min_tasks: int = 0
    executor_max_price: float = 0.0
    executor_verified_only: bool = False
    executor_show_new: bool = True
    require_identity_verification: bool = False  # hide unverified providers + block accepting jobs
    soro_webhook_token: Optional[str] = None  # secret for Soro (trysoro.com) blog auto-publish webhook
    soro_embed_url: Optional[str] = None  # Soro embed widget script src (app.trysoro.com/api/embed/...)
    soro_rss_url: Optional[str] = None  # Soro RSS feed URL — backend fetches & server-renders SEO blog pages
    soro_rss_last_sync: Optional[str] = None  # ISO timestamp of last successful RSS sync

    # ===== PHOTO STORAGE SETTINGS =====
    photo_storage_path: str = "./task_photos"   # Local disk path for saved photos
    photo_auto_cleanup_enabled: bool = False    # Enable automatic cleanup
    photo_retention_days: int = 180             # Delete/archive after N days (30/90/180/365)
    photo_cleanup_action: str = "delete"        # "delete" | "archive" (move to zip on disk)
    photo_archive_path: str = "./task_photos_archive"  # Where to archive old photos
    photo_max_size_mb: float = 5.0             # Max size per photo (MB)
    photo_cleanup_last_run: Optional[datetime] = None

    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class SettingsUpdate(BaseModel):
    # API Keys
    stripe_api_key: Optional[str] = None
    stripe_webhook_secret: Optional[str] = None
    telegram_bot_token: Optional[str] = None
    ai_enabled: Optional[bool] = None

    # Client settings
    allow_client_executor_selection: Optional[bool] = None
    show_executor_ratings_to_client: Optional[bool] = None
    allow_client_reviews: Optional[bool] = None
    show_executor_phone_to_client: Optional[bool] = None
    show_pricing_to_client: Optional[bool] = None
    allow_offers_mode: Optional[bool] = None
    show_tasker_location: Optional[bool] = None

    # Tasker settings
    show_client_phone_to_executor: Optional[bool] = None
    allow_executor_price_change: Optional[bool] = None
    show_task_address_to_executor: Optional[bool] = None
    allow_tasker_decline: Optional[bool] = None
    show_client_name_before_accept: Optional[bool] = None

    # Payment settings
    enable_stripe_payments: Optional[bool] = None
    use_payment_hold: Optional[bool] = None
    enable_tips: Optional[bool] = None
    min_tip_amount: Optional[float] = None
    max_tip_percent: Optional[float] = None
    enable_stripe_connect: Optional[bool] = None
    instant_payout_enabled: Optional[bool] = None
    payout_delay_days: Optional[int] = None

    # Commission & Fees
    apply_admin_commission: Optional[bool] = None
    admin_commission_percentage: Optional[float] = None
    fixed_booking_fee: Optional[float] = None
    minimum_task_price: Optional[float] = None
    cancellation_fee_percent: Optional[float] = None

    # Matching
    default_search_radius_km: Optional[float] = None
    max_search_radius_km: Optional[float] = None
    enable_geo_matching: Optional[bool] = None
    priority_verified_taskers: Optional[bool] = None
    show_tasker_distance: Optional[bool] = None

    # Display
    default_language: Optional[str] = None
    currency: Optional[str] = None
    currency_symbol: Optional[str] = None
    date_format: Optional[str] = None
    time_format: Optional[str] = None

    # Language Settings
    available_languages: Optional[List[str]] = None  # ['en', 'es', 'uk']
    enable_geolocation_language: Optional[bool] = None

    # Payment Methods
    payment_methods_enabled: Optional[Dict[str, bool]] = None  # {'stripe': true, 'zelle': true, 'venmo': true}
    stripe_public_key: Optional[str] = None
    stripe_secret_key: Optional[str] = None
    zelle_instructions: Optional[str] = None
    venmo_instructions: Optional[str] = None

    # Firebase Push Notifications
    firebase_server_key: Optional[str] = None
    firebase_project_id: Optional[str] = None

    # Moderation
    require_profile_approval: Optional[bool] = None
    require_id_verification: Optional[bool] = None
    auto_approve_taskers: Optional[bool] = None
    enable_dispute_system: Optional[bool] = None

    # Notifications
    send_email_notifications: Optional[bool] = None
    send_push_notifications: Optional[bool] = None
    send_sms_notifications: Optional[bool] = None
    # Executor listing controls
    executor_listing_sort: Optional[str] = None
    executor_min_rating: Optional[float] = None
    executor_min_tasks: Optional[int] = None
    executor_max_price: Optional[float] = None
    executor_verified_only: Optional[bool] = None
    executor_show_new: Optional[bool] = None
    require_identity_verification: Optional[bool] = None
    # Photo storage controls
    photo_storage_path: Optional[str] = None
    photo_auto_cleanup_enabled: Optional[bool] = None
    photo_retention_days: Optional[int] = None
    photo_cleanup_action: Optional[str] = None
    photo_archive_path: Optional[str] = None
    photo_max_size_mb: Optional[float] = None

# Promo codes
class PromoCode(BaseModel):
    code_id: str
    code: str
    discount_type: str  # percent, fixed
    discount_value: float
    min_order_amount: Optional[float] = None
    max_uses: Optional[int] = None
    uses_count: int = 0
    valid_from: Optional[datetime] = None
    valid_until: Optional[datetime] = None
    is_active: bool = True
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class PromoCodeCreate(BaseModel):
    code: str
    discount_type: str
    discount_value: float
    min_order_amount: Optional[float] = None
    max_uses: Optional[int] = None
    valid_from: Optional[str] = None
    valid_until: Optional[str] = None

# Dispute model
class Dispute(BaseModel):
    dispute_id: str
    booking_id: str
    raised_by: str  # user_id
    against: str  # user_id
    reason: str
    description: str
    status: str = "open"  # open, investigating, resolved, closed
    resolution: Optional[str] = None
    refund_amount: Optional[float] = None
    admin_notes: Optional[str] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    resolved_at: Optional[datetime] = None

class DisputeCreate(BaseModel):
    booking_id: str
    reason: str
    description: str

# ==================== CMS MODELS ====================

class CMSContentType(str, Enum):
    PAGE = "page"
    FAQ = "faq"
    BLOG_POST = "blog_post"
    ANNOUNCEMENT = "announcement"
    HELP_ARTICLE = "help_article"

class CMSContent(BaseModel):
    content_id: str
    content_type: str  # page, faq, blog_post, announcement
    slug: str  # URL-friendly identifier
    title: str
    title_uk: Optional[str] = None  # Ukrainian translation
    content: str  # HTML or Markdown
    content_uk: Optional[str] = None
    excerpt: Optional[str] = None
    featured_image: Optional[str] = None
    category: Optional[str] = None
    tags: List[str] = []
    author_id: Optional[str] = None
    is_published: bool = False
    is_featured: bool = False
    sort_order: int = 0
    meta_title: Optional[str] = None
    meta_description: Optional[str] = None
    view_count: int = 0
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    published_at: Optional[datetime] = None

class CMSContentCreate(BaseModel):
    content_type: str
    slug: str
    title: str
    title_uk: Optional[str] = None
    content: str
    content_uk: Optional[str] = None
    excerpt: Optional[str] = None
    featured_image: Optional[str] = None
    category: Optional[str] = None
    tags: List[str] = []
    is_published: bool = False
    is_featured: bool = False
    sort_order: int = 0
    meta_title: Optional[str] = None
    meta_description: Optional[str] = None

class CMSContentUpdate(BaseModel):
    title: Optional[str] = None
    title_uk: Optional[str] = None
    content: Optional[str] = None
    content_uk: Optional[str] = None
    excerpt: Optional[str] = None
    featured_image: Optional[str] = None
    category: Optional[str] = None
    tags: Optional[List[str]] = None
    is_published: Optional[bool] = None
    is_featured: Optional[bool] = None
    sort_order: Optional[int] = None
    meta_title: Optional[str] = None
    meta_description: Optional[str] = None

class FAQItem(BaseModel):
    faq_id: str
    question: str
    question_uk: Optional[str] = None
    answer: str
    answer_uk: Optional[str] = None
    category: Optional[str] = None  # general, payments, services, account
    sort_order: int = 0
    is_published: bool = True
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class FAQCreate(BaseModel):
    question: str
    question_uk: Optional[str] = None
    answer: str
    answer_uk: Optional[str] = None
    category: Optional[str] = None
    sort_order: int = 0
    is_published: bool = True

class PaymentTransaction(BaseModel):
    transaction_id: str
    booking_id: str
    user_id: str
    amount: float
    currency: str
    session_id: str
    payment_status: str  # pending, paid, failed, expired
    metadata: Optional[Dict[str, Any]] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

# ==================== NOTIFICATIONS ====================

class NotificationType(str, Enum):
    BOOKING_CREATED = "booking_created"
    BOOKING_ASSIGNED = "booking_assigned"
    BOOKING_ACCEPTED = "booking_accepted"
    BOOKING_STARTED = "booking_started"
    BOOKING_COMPLETED = "booking_completed"
    BOOKING_CANCELLED = "booking_cancelled"
    TASK_ASSIGNED = "task_assigned"
    TASK_UPDATED = "task_updated"
    NEW_MESSAGE = "new_message"
    PAYMENT_RECEIVED = "payment_received"
    PAYOUT_COMPLETED = "payout_completed"
    DOCUMENT_APPROVED = "document_approved"
    DOCUMENT_REJECTED = "document_rejected"
    REVIEW_RECEIVED = "review_received"
    SYSTEM = "system"

class Notification(BaseModel):
    notification_id: str
    user_id: str
    notification_type: str
    title: str
    message: str
    related_id: Optional[str] = None  # booking_id, task_id, etc.
    related_type: Optional[str] = None  # booking, task, message
    is_read: bool = False
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


# ==================== BLOG / COMMUNITY FEED ====================

class BlogPost(BaseModel):
    post_id: str
    author_id: str
    author_role: str  # client / provider / admin
    author_name: Optional[str] = None
    author_avatar: Optional[str] = None
    title: str
    description: str
    images: List[str] = []  # base64 data URLs or remote URLs
    tags: List[str] = []
    category: Optional[str] = None  # e.g. cleaning, plumbing — for filtering
    booking_id: Optional[str] = None  # optional link to a completed booking
    likes_count: int = 0
    comments_count: int = 0
    is_published: bool = True
    is_pinned: bool = False
    slug: Optional[str] = None  # SEO url slug for server-rendered /blog/{slug} pages
    content_html: Optional[str] = None  # sanitized full HTML body (Soro articles) for server rendering
    cover_image: Optional[str] = None  # hero image URL for SEO/OG tags
    source: Optional[str] = None  # "soro" for RSS-imported articles, None for user posts
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: Optional[datetime] = None


class BlogPostCreate(BaseModel):
    title: str
    description: str
    images: List[str] = []
    tags: List[str] = []
    category: Optional[str] = None
    booking_id: Optional[str] = None


class BlogPostUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    images: Optional[List[str]] = None
    tags: Optional[List[str]] = None
    category: Optional[str] = None


class BlogComment(BaseModel):
    comment_id: str
    post_id: str
    author_id: str
    author_name: Optional[str] = None
    author_avatar: Optional[str] = None
    text: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class BlogCommentCreate(BaseModel):
    text: str


class NotificationCreate(BaseModel):
    user_id: str
    notification_type: str
    title: str
    message: str
    related_id: Optional[str] = None
    related_type: Optional[str] = None

# ==================== GEOFENCING / SERVICE ZONES ====================

class ServiceZone(BaseModel):
    zone_id: str
    name: str
    description: Optional[str] = None
    # Polygon coordinates (list of [lat, lng] pairs)
    coordinates: List[List[float]]  # [[lat1, lng1], [lat2, lng2], ...]
    # Center point for display
    center_lat: float
    center_lng: float
    # Zone settings
    is_active: bool = True
    service_fee_multiplier: float = 1.0  # 1.0 = normal, 1.5 = 50% higher
    min_order_amount: float = 0
    max_distance_km: float = 50  # Max distance tasker can travel
    # Stats
    active_taskers: int = 0
    color: str = "#22c55e"  # For map display
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class ServiceZoneCreate(BaseModel):
    name: str
    description: Optional[str] = None
    coordinates: List[List[float]]
    center_lat: float
    center_lng: float
    service_fee_multiplier: float = 1.0
    min_order_amount: float = 0
    max_distance_km: float = 50
    color: str = "#22c55e"

class ServiceZoneUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    coordinates: Optional[List[List[float]]] = None
    center_lat: Optional[float] = None
    center_lng: Optional[float] = None
    is_active: Optional[bool] = None
    service_fee_multiplier: Optional[float] = None
    min_order_amount: Optional[float] = None
    max_distance_km: Optional[float] = None
    color: Optional[str] = None

# ==================== INVOICE ENHANCED ====================

class InvoiceCreate(BaseModel):
    booking_id: str
    notes: Optional[str] = None
    additional_charges: Optional[float] = 0
    additional_charges_description: Optional[str] = None
    # New fields
    hours_worked: Optional[float] = None        # e.g. 1.25 = 1h 15min
    materials_cost: Optional[float] = 0.0
    materials_description: Optional[str] = None
    closing_message: Optional[str] = None
    ongoing_job: Optional[bool] = False
    client_review_rating: Optional[float] = None   # provider rates client (1-5)
    client_review_comment: Optional[str] = None

class InvoiceLineItem(BaseModel):
    description: str
    quantity: float = 1
    unit_price: float
    total: float

# Helper functions
def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')

def verify_password(password: str, password_hash: str) -> bool:
    return bcrypt.checkpw(password.encode('utf-8'), password_hash.encode('utf-8'))

async def get_current_user(authorization: Optional[str] = Header(None), request: Request = None) -> User:
    """Get current user from session token (cookie or header)"""
    session_token = None

    # Try to get from cookie first
    if request:
        session_token = request.cookies.get("session_token")

    # Fallback to Authorization header
    if not session_token and authorization:
        if authorization.startswith("Bearer "):
            session_token = authorization.replace("Bearer ", "")

    if not session_token:
        raise HTTPException(status_code=401, detail="Not authenticated")

    # Find session in database
    session_doc = await db.user_sessions.find_one({"session_token": session_token}, {"_id": 0})
    if not session_doc:
        raise HTTPException(status_code=401, detail="Invalid session")

    # Check expiry
    expires_at = session_doc["expires_at"]
    if isinstance(expires_at, str):
        expires_at = datetime.fromisoformat(expires_at)
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at < datetime.now(timezone.utc):
        raise HTTPException(status_code=401, detail="Session expired")

    # Get user
    user_doc = await db.users.find_one({"user_id": session_doc["user_id"]}, {"_id": 0})
    if not user_doc:
        raise HTTPException(status_code=401, detail="User not found")

    user = User(**user_doc)

    # Check if user is blocked
    if user.is_blocked:
        # Check if temporary block expired
        if user.blocked_until:
            blocked_until = user.blocked_until
            if isinstance(blocked_until, str):
                blocked_until = datetime.fromisoformat(blocked_until)
            if blocked_until.tzinfo is None:
                blocked_until = blocked_until.replace(tzinfo=timezone.utc)

            if blocked_until < datetime.now(timezone.utc):
                # Unblock automatically
                await db.users.update_one(
                    {"user_id": user.user_id},
                    {"$set": {"is_blocked": False, "blocked_until": None, "blocked_reason": None}}
                )
                user.is_blocked = False
            else:
                raise HTTPException(
                    status_code=403,
                    detail=f"Account blocked until {blocked_until.isoformat()}. Reason: {user.blocked_reason or 'Not specified'}"
                )
        else:
            # Permanent block
            raise HTTPException(
                status_code=403,
                detail=f"Account permanently blocked. Reason: {user.blocked_reason or 'Not specified'}"
            )

    return user


async def get_current_user_optional(
    authorization: Optional[str] = Header(None),
    request: Request = None,
) -> Optional[User]:
    """Return the current user if a valid session is present, otherwise None.

    Use for public-but-personalized endpoints (e.g. landing-page executor list)
    that must work for guests without raising 401.
    """
    try:
        return await get_current_user(authorization=authorization, request=request)
    except HTTPException:
        return None


async def require_admin(current_user: User = Depends(get_current_user)) -> User:
    if current_user.role != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Admin access required")
    return current_user

async def require_admin_or_support(current_user: User = Depends(get_current_user)) -> User:
    if current_user.role not in (UserRole.ADMIN, UserRole.SUPPORT):
        raise HTTPException(status_code=403, detail="Admin or support access required")
    return current_user

async def require_admin_or_moderator(current_user: User = Depends(get_current_user)) -> User:
    if current_user.role not in (UserRole.ADMIN, UserRole.MODERATOR):
        raise HTTPException(status_code=403, detail="Admin or moderator access required")
    return current_user

async def get_settings() -> Settings:
    """Get app settings from database"""
    settings_doc = await db.settings.find_one({"setting_id": "app_settings"}, {"_id": 0})
    if not settings_doc:
        # Create default settings
        default_settings = Settings()
        await db.settings.insert_one(default_settings.dict())
        return default_settings
    return Settings(**settings_doc)

async def _resolve_telegram_token() -> Optional[str]:
    """Bot token, preferring the admin Integrations panel (integration_keys)
    and falling back to app settings for backward compatibility."""
    try:
        keys = await _get_integration_keys()
        tok = (keys.get("telegram_bot_token") or "").strip()
        if tok:
            return tok
    except Exception:
        pass
    try:
        settings = await get_settings()
        return (settings.telegram_bot_token or "").strip() or None
    except Exception:
        return None


async def send_telegram_notification(chat_id: str, message: str, parse_mode: str = "HTML"):
    """Send a Telegram message via the Bot API (httpx). Best-effort."""
    if not chat_id:
        return False
    token = await _resolve_telegram_token()
    if not token:
        logger.info("Telegram bot token not configured — skipping message")
        return False
    try:
        async with httpx.AsyncClient(timeout=10.0) as http:
            r = await http.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json={"chat_id": chat_id, "text": message[:4000],
                      "parse_mode": parse_mode, "disable_web_page_preview": True},
            )
        if r.status_code != 200:
            logger.warning("Telegram sendMessage failed %s: %s", r.status_code, r.text[:300])
            return False
        return True
    except Exception as e:
        logger.error("Telegram send error: %s", e)
        return False


async def _telegram_admin_chat_ids() -> List[str]:
    """All chat ids that should receive admin alerts: the global admin chat id
    (Integrations panel) plus every admin user who linked their Telegram."""
    ids: List[str] = []
    try:
        keys = await _get_integration_keys()
        gid = (keys.get("telegram_admin_chat_id") or "").strip()
        if gid:
            ids.append(gid)
    except Exception:
        pass
    try:
        admins = await db.users.find(
            {"role": {"$in": ["admin", "moderator"]}, "telegram_chat_id": {"$nin": [None, ""]}},
            {"_id": 0, "telegram_chat_id": 1},
        ).to_list(100)
        for a in admins:
            cid = str(a.get("telegram_chat_id") or "").strip()
            if cid:
                ids.append(cid)
    except Exception:
        pass
    # de-dupe, keep order
    seen = set()
    out = []
    for c in ids:
        if c not in seen:
            seen.add(c)
            out.append(c)
    return out


async def _notify_admins_telegram(message: str):
    """Fire-and-forget Telegram alert to all admin chat ids. Respects the
    enable_telegram_notifications toggle (default on when a token exists)."""
    try:
        keys = await _get_integration_keys()
        if keys.get("enable_telegram_notifications") is False:
            return
        if not await _resolve_telegram_token():
            return
        for cid in await _telegram_admin_chat_ids():
            await send_telegram_notification(cid, message)
    except Exception as e:
        logger.warning("Admin Telegram notify failed: %s", e)


async def _notify_admins_email(subject: str, body: str):
    """Email all admins/moderators (and support_email) — used for operational alerts."""
    try:
        keys = await _get_integration_keys()
        emails = set()
        se = (keys.get("support_email") or "").strip().lower()
        if se:
            emails.add(se)
        admins = await db.users.find(
            {"role": {"$in": ["admin", "moderator"]}}, {"_id": 0, "email": 1}
        ).to_list(100)
        for a in admins:
            if a.get("email"):
                emails.add(a["email"].strip().lower())
        for e in emails:
            await _send_email_now(e, subject, body)
    except Exception as ex:
        logger.warning("Admin email notify failed: %s", ex)


async def _notify_admins(subject: str, message: str):
    """Alert admins via BOTH email and Telegram (fire-and-forget)."""
    await _notify_admins_email(subject, message)
    await _notify_admins_telegram(f"<b>{subject}</b>\n{message}")


async def create_notification(
    user_id: str,
    notification_type: str,
    title: str,
    message: str,
    related_id: Optional[str] = None,
    related_type: Optional[str] = None
):
    """Create an in-app notification for a user"""
    notification = Notification(
        notification_id=f"notif_{uuid.uuid4().hex[:12]}",
        user_id=user_id,
        notification_type=notification_type,
        title=title,
        message=message,
        related_id=related_id,
        related_type=related_type
    )
    await db.notifications.insert_one(notification.dict())
    return notification


# ==================== EMAIL / SMS DELIVERY ====================

# Provider "trip fee" (a.k.a. service-call / callout fee): a flat amount the
# provider charges for travelling to the client. Charged once, on top of the
# per-minute labor. Optional per provider (0 = none).
async def _get_integration_keys() -> Dict[str, Any]:
    """Read admin-managed integration keys from DB. Returns {} if not configured.
    Seeds the default Plivo SMS credentials on first read so SMS works out of the box."""
    try:
        doc = await db.integration_keys.find_one({"setting_id": "integration_keys"}, {"_id": 0})
        doc = doc or {}
        if not doc.get("plivo_auth_id") or not doc.get("plivo_auth_token"):
            await db.integration_keys.update_one(
                {"setting_id": "integration_keys"},
                {"$set": {
                    "plivo_auth_id": doc.get("plivo_auth_id") or PLIVO_DEFAULT_AUTH_ID,
                    "plivo_auth_token": doc.get("plivo_auth_token") or PLIVO_DEFAULT_AUTH_TOKEN,
                }},
                upsert=True,
            )
            doc["plivo_auth_id"] = doc.get("plivo_auth_id") or PLIVO_DEFAULT_AUTH_ID
            doc["plivo_auth_token"] = doc.get("plivo_auth_token") or PLIVO_DEFAULT_AUTH_TOKEN
        if not doc.get("giftbit_api_key"):
            await db.integration_keys.update_one(
                {"setting_id": "integration_keys"},
                {"$set": {
                    "giftbit_api_key": GIFTBIT_DEFAULT_API_KEY,
                    "giftbit_environment": doc.get("giftbit_environment") or "testbed",
                    "enable_giftbit": True if doc.get("enable_giftbit") is None else doc.get("enable_giftbit"),
                }},
                upsert=True,
            )
            doc["giftbit_api_key"] = GIFTBIT_DEFAULT_API_KEY
            doc["giftbit_environment"] = doc.get("giftbit_environment") or "testbed"
            doc["enable_giftbit"] = True if doc.get("enable_giftbit") is None else doc.get("enable_giftbit")
        return doc
    except Exception:
        return {}


async def _send_email_sendgrid(to_email: str, subject: str, body_text: str, reply_to: Optional[str] = None) -> bool:
    """Send an email via SendGrid. Returns True on success, False on any failure.
    Never raises — notifications must not break the main request flow."""
    ok, _ = await _sendgrid_send(to_email, subject, body_text, reply_to=reply_to)
    return ok


async def _sendgrid_send(to_email: str, subject: str, body_text: str, reply_to: Optional[str] = None) -> tuple:
    """Send via SendGrid. Returns (ok, error_text)."""
    if not to_email:
        return False, "No recipient email"
    keys = await _get_integration_keys()
    if not keys.get("enable_email_notifications", True):
        return False, "Email notifications are turned off in Integrations"
    api_key = keys.get("sendgrid_api_key")
    from_email = keys.get("sendgrid_from_email")
    if not api_key or not from_email:
        logger.info("SendGrid not configured — skipping email to %s", to_email)
        return False, "SendGrid API key or from email is missing"
    try:
        async with httpx.AsyncClient(timeout=10.0) as http:
            r = await http.post(
                "https://api.sendgrid.com/v3/mail/send",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "personalizations": [{
                        "to": [{"email": to_email}],
                        "subject": subject,
                        **(({"reply_to": {"email": reply_to}}) if reply_to else {}),
                    }],
                    "from": {"email": from_email, "name": "Ono-Fix"},
                    "content": [{"type": "text/plain", "value": body_text}],
                },
            )
        if r.status_code >= 400:
            logger.warning("SendGrid email failed %s: %s", r.status_code, r.text[:200])
            return False, f"SendGrid {r.status_code}: {r.text[:200]}"
        logger.info("SendGrid email sent to %s", to_email)
        return True, None
    except Exception as e:
        logger.warning("SendGrid email error: %s", e)
        return False, f"SendGrid error: {e}"


async def _resend_send(to_email: str, subject: str, body_text: str, reply_to: Optional[str] = None) -> tuple:
    """Send via Resend. Returns (ok, error_text)."""
    if not to_email:
        return False, "No recipient email"
    keys = await _get_integration_keys()
    api_key = keys.get("resend_api_key")
    from_email = keys.get("resend_from_email") or "Ono-Fix <support@ono-fix.com>"
    if not api_key:
        logger.info("Resend not configured — skipping email to %s", to_email)
        return False, "Resend API key is missing"
    html = "<p>" + (body_text or "").replace("\n", "<br>") + "</p>"
    try:
        async with httpx.AsyncClient(timeout=10.0) as http:
            r = await http.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={"from": from_email, "to": [to_email], "subject": subject, "text": body_text, "html": html,
                      **(({"reply_to": reply_to}) if reply_to else {})},
            )
        if r.status_code >= 400:
            logger.warning("Resend email failed %s: %s", r.status_code, r.text[:300])
            return False, f"Resend {r.status_code}: {r.text[:200]}"
        logger.info("Resend email sent to %s", to_email)
        return True, None
    except Exception as e:
        logger.warning("Resend email error: %s", e)
        return False, f"Resend error: {e}"


async def _send_email_resend(to_email: str, subject: str, body_text: str, reply_to: Optional[str] = None) -> bool:
    """Send an email via Resend (https://api.resend.com/emails). Returns True on success."""
    ok, _ = await _resend_send(to_email, subject, body_text, reply_to=reply_to)
    return ok


async def _send_email(to_email: str, subject: str, body_text: str, reply_to: Optional[str] = None) -> bool:
    """Unified email sender. Provider selectable in admin (email_provider), Resend is default.
    Falls back to the other provider if the preferred one isn't configured."""
    keys = await _get_integration_keys()
    if not keys.get("enable_email_notifications", True):
        return False
    provider = (keys.get("email_provider") or "resend").lower()
    order = ["resend", "sendgrid"] if provider != "sendgrid" else ["sendgrid", "resend"]
    for p in order:
        if p == "resend" and keys.get("resend_api_key"):
            if await _send_email_resend(to_email, subject, body_text, reply_to=reply_to):
                return True
        elif p == "sendgrid" and keys.get("sendgrid_api_key") and keys.get("sendgrid_from_email"):
            if await _send_email_sendgrid(to_email, subject, body_text, reply_to=reply_to):
                return True
    logger.info("No email provider sent message to %s (provider=%s)", to_email, provider)
    return False


async def _send_email_diagnostic(to_email: str, subject: str, body_text: str) -> Dict[str, Any]:
    """Try the configured providers and return the reason a send failed."""
    keys = await _get_integration_keys()
    provider = (keys.get("email_provider") or "resend").lower()
    order = ["resend", "sendgrid"] if provider != "sendgrid" else ["sendgrid", "resend"]
    errors: List[str] = []
    for p in order:
        if p == "resend" and keys.get("resend_api_key"):
            ok, err = await _resend_send(to_email, subject, body_text)
            if ok:
                return {"sent": True, "provider": "resend", "to": to_email}
            if err:
                errors.append(err)
        elif p == "sendgrid" and keys.get("sendgrid_api_key") and keys.get("sendgrid_from_email"):
            ok, err = await _sendgrid_send(to_email, subject, body_text)
            if ok:
                return {"sent": True, "provider": "sendgrid", "to": to_email}
            if err:
                errors.append(err)
    return {
        "sent": False,
        "to": to_email,
        "error": "; ".join(errors) if errors else "No email provider is configured. Add a Resend or SendGrid key in Integrations.",
    }


async def _send_email_now(to_email: str, subject: str, body_text: str, reply_to: Optional[str] = None) -> bool:
    """Admin broadcast email sender. Same provider selection as _send_email but
    IGNORES the enable_email_notifications toggle (an explicit admin campaign
    must always attempt delivery)."""
    keys = await _get_integration_keys()
    provider = (keys.get("email_provider") or "resend").lower()
    order = ["resend", "sendgrid"] if provider != "sendgrid" else ["sendgrid", "resend"]
    for p in order:
        if p == "resend" and keys.get("resend_api_key"):
            if await _send_email_resend(to_email, subject, body_text, reply_to=reply_to):
                return True
        elif p == "sendgrid" and keys.get("sendgrid_api_key") and keys.get("sendgrid_from_email"):
            if await _send_email_sendgrid(to_email, subject, body_text, reply_to=reply_to):
                return True
    return False


WELCOME_EMAIL_DEFAULTS = {
    "enabled": True,
    "client_subject": "Welcome to Ono-Fix — here's how it works",
    "client_body": (
        "Hi {name},\n\n"
        "Welcome to Ono-Fix! We connect you with trusted local pros for home services.\n\n"
        "How it works:\n"
        "1. Post a job or browse pros in your area.\n"
        "2. Chat, agree on the details, and schedule the work.\n"
        "3. Pay securely only after the work is confirmed done.\n\n"
        "A few house rules:\n"
        "- Keep all communication and payments inside the app for your protection.\n"
        "- Provide clear job details so pros can help you fast.\n"
        "- Confirm completed work honestly so everyone stays protected.\n\n"
        "Rewards: Earn loyalty points on every completed job, plus bonus points when you refer "
        "friends. Redeem them for discounts and gift cards in the Rewards section.\n\n"
        "Need help? Just reply to this email or use in-app Support.\n\n"
        "— The Ono-Fix Team"
    ),
    "provider_subject": "Welcome to Ono-Fix — start earning",
    "provider_body": (
        "Hi {name},\n\n"
        "Welcome to Ono-Fix! You're now part of our network of trusted local pros.\n\n"
        "Getting started:\n"
        "1. Complete your profile: skills, service area, rates and availability.\n"
        "2. Verify your identity so clients can book you.\n"
        "3. Accept jobs, chat with clients, and get paid securely.\n\n"
        "Platform rules:\n"
        "- Keep all communication and payments inside the app.\n"
        "- Show up on time and deliver quality work as agreed.\n"
        "- Confirm daily work honestly — this protects you and the client.\n"
        "- You work as an independent contractor; please follow the Service Provider Agreement.\n\n"
        "Rewards & ranking: Great ratings and completed jobs boost your ranking, so you appear "
        "higher to clients and get more work. You can also earn bonus points by referring other pros.\n\n"
        "Need help? Reply to this email or use in-app Support.\n\n"
        "— The Ono-Fix Team"
    ),
}


async def _get_welcome_settings() -> Dict[str, Any]:
    """Welcome-email templates + on/off toggle, admin-editable. Falls back to defaults."""
    doc = await db.app_settings.find_one({"setting_id": "welcome_emails"}, {"_id": 0}) or {}
    out = dict(WELCOME_EMAIL_DEFAULTS)
    for k in ("client_subject", "client_body", "provider_subject", "provider_body"):
        if doc.get(k):
            out[k] = doc[k]
    if doc.get("enabled") is not None:
        out["enabled"] = bool(doc["enabled"])
    return out


async def _send_welcome_email(user_dict: Dict[str, Any], force: bool = False):
    """Fire-and-forget welcome email based on role. Respects the welcome on/off
    toggle unless force=True (explicit admin resend)."""
    try:
        cfg = await _get_welcome_settings()
        if not force and not cfg.get("enabled"):
            return
        to_email = (user_dict.get("email") or "").strip()
        if not to_email:
            return
        role = str(user_dict.get("role") or "").lower()
        name = user_dict.get("name") or "there"
        if "provider" in role:
            subject = cfg["provider_subject"]
            body = cfg["provider_body"]
        else:
            subject = cfg["client_subject"]
            body = cfg["client_body"]
        body = body.replace("{name}", name)
        subject = subject.replace("{name}", name)
        await _send_email_now(to_email, subject, body)
    except Exception as e:
        logger.warning("Welcome email failed for %s: %s", user_dict.get("email"), e)


async def _run_email_campaign(campaign_id: str, emails: List[str], subject: str, body_text: str):
    """Background worker: send a campaign to a list of emails, updating counters."""
    sent = 0
    failed = 0
    for e in emails:
        try:
            ok = await _send_email_now(e, subject, body_text)
        except Exception as ex:
            logger.warning("Campaign %s send error to %s: %s", campaign_id, e, ex)
            ok = False
        if ok:
            sent += 1
        else:
            failed += 1
        if (sent + failed) % 10 == 0:
            await db.email_campaigns.update_one(
                {"campaign_id": campaign_id}, {"$set": {"sent": sent, "failed": failed}}
            )
    await db.email_campaigns.update_one(
        {"campaign_id": campaign_id},
        {"$set": {"sent": sent, "failed": failed, "status": "completed",
                  "completed_at": datetime.now(timezone.utc).isoformat()}},
    )
    logger.info("Campaign %s completed: %s sent, %s failed", campaign_id, sent, failed)


PLIVO_DEFAULT_AUTH_ID = "MANDEWMTDLZJCTZJJINC"
PLIVO_DEFAULT_AUTH_TOKEN = "ZjAzYjUzNTEtN2Y2MS00ZDI2LTYxZWItMGQ2NmVk"
# Infobip SMS (default provider) — admin can override in the panel.
INFOBIP_DEFAULT_BASE_URL = "https://9j8ygd.api.infobip.com"
INFOBIP_DEFAULT_API_KEY = "6e4bce80bb57e8a78540ab17be898f4b-e274089d-cb2f-4964-a2f5-c1fadc597ee0"
INFOBIP_DEFAULT_SENDER = "18335925136"
# Giftbit (loyalty rewards gift cards) — default testbed key, admin can override in the panel.
GIFTBIT_DEFAULT_API_KEY = "eyJ0eXAiOiJKV1QiLCJhbGciOiJTSEEyNTYifQ==.OHlPSzdyMnVLUzVrSjc4MHhmL0V1RG5KTXRVNElLbW5jZHNXVFBsZUhiTWowckQ5MEdQWFh4OWRydjRVa2tseXk5a1dlc1pXSHJZUEpoVFlNNzd3V3BzVTVDTmpIRDRCMXhoRmdiaHZmUzJsRVJVYThKSmE1clFoREY0Qkd0L0o=.A1Nl6QDow5iYxdKku+PcBn9ydaBUO8J4lQ+kqsna/BQ="


def _plivo_creds(keys: dict) -> Tuple[str, str, str]:
    """Resolve Plivo Auth ID / Auth Token / sender number, falling back to the
    platform defaults for the credentials when the admin hasn't set them."""
    auth_id = (keys.get("plivo_auth_id") or PLIVO_DEFAULT_AUTH_ID or "").strip()
    auth_token = (keys.get("plivo_auth_token") or PLIVO_DEFAULT_AUTH_TOKEN or "").strip()
    src = (keys.get("plivo_src") or keys.get("twilio_from_phone") or "").strip()
    return auth_id, auth_token, src


def _infobip_cfg(keys: dict) -> Tuple[str, str, str]:
    """Resolve Infobip base URL / API key / sender, falling back to platform defaults."""
    base = (keys.get("infobip_base_url") or INFOBIP_DEFAULT_BASE_URL or "").strip().rstrip("/")
    if base and not base.startswith("http"):
        base = "https://" + base
    api_key = (keys.get("infobip_api_key") or INFOBIP_DEFAULT_API_KEY or "").strip()
    sender = (keys.get("infobip_sender") or INFOBIP_DEFAULT_SENDER or "").strip()
    return base, api_key, sender


async def _send_sms_infobip(to_phone: str, body: str, keys: dict, verify_delivery: bool = False) -> Tuple[bool, Optional[str]]:
    """Send an SMS via Infobip (POST {base}/sms/3/messages). Returns (success, error).
    When verify_delivery=True, polls the delivery report once so rejections
    (e.g. unverified toll-free sender) surface immediately instead of silently."""
    base, api_key, sender = _infobip_cfg(keys)
    if not base or not api_key:
        return False, "Infobip is not configured (set Base URL and API key in admin)"
    if not sender:
        return False, "Infobip sender is not configured"
    # Infobip expects digits only in international format (strip +, spaces, dashes, parentheses)
    dst = re.sub(r"[^\d]", "", to_phone or "")
    snd = re.sub(r"[^\d]", "", sender or "") or sender.strip()
    if len(dst) < 8:
        return False, "Invalid destination number (use international format, e.g. +13317713444)"
    payload = {"messages": [{
        "sender": snd,
        "destinations": [{"to": dst}],
        "content": {"text": body[:1500]},
    }]}
    try:
        async with httpx.AsyncClient(timeout=15.0) as http:
            r = await http.post(
                f"{base}/sms/3/messages",
                headers={"Authorization": f"App {api_key}", "Accept": "application/json",
                         "Content-Type": "application/json"},
                json=payload,
            )
        if not (200 <= r.status_code < 300):
            logger.warning("Infobip SMS failed %s: %s", r.status_code, r.text[:400])
            err = f"Infobip error {r.status_code}"
            try:
                d = r.json()
                msg = (((d.get("requestError") or {}).get("serviceException") or {}).get("text")
                       or d.get("message"))
                if msg:
                    err = f"Infobip: {msg}"
            except Exception:
                pass
            return False, err
        message_id = None
        try:
            d = r.json()
            m0 = (d.get("messages") or [{}])[0]
            message_id = m0.get("messageId")
            st = m0.get("status") or {}
            group = st.get("groupName", "")
            if group in ("UNDELIVERABLE", "REJECTED", "EXPIRED"):
                return False, _infobip_status_msg(st)
        except Exception:
            pass
        # Poll the delivery report once so permanent rejections surface right away.
        if verify_delivery and message_id and base and api_key:
            await asyncio.sleep(2.5)
            try:
                async with httpx.AsyncClient(timeout=10.0) as http:
                    rr = await http.get(
                        f"{base}/sms/1/reports",
                        params={"messageId": message_id},
                        headers={"Authorization": f"App {api_key}", "Accept": "application/json"},
                    )
                if 200 <= rr.status_code < 300:
                    res = (rr.json().get("results") or [])
                    if res:
                        rst = res[0].get("status") or {}
                        if rst.get("groupName") in ("UNDELIVERABLE", "REJECTED", "EXPIRED"):
                            return False, _infobip_status_msg(rst, res[0].get("error"))
            except Exception as e:
                logger.info("Infobip delivery report check skipped: %s", e)
        logger.info("Infobip SMS sent to %s (id=%s)", to_phone, message_id)
        return True, None
    except Exception as e:
        logger.warning("Infobip SMS error: %s", e)
        return False, f"Infobip connection error: {e}"


def _infobip_status_msg(status: dict, error: Optional[dict] = None) -> str:
    """Build a human-readable reason from an Infobip status/error object."""
    name = (status or {}).get("name") or (status or {}).get("groupName") or "rejected"
    desc = (status or {}).get("description") or ""
    if error and error.get("description"):
        return f"Infobip rejected the SMS: {error['description']} ({error.get('name') or name})"
    if "SOURCE" in name.upper() or "NOT_VERIFIED" in name.upper():
        return "Infobip rejected the SMS: the sender number is not verified/approved yet (Toll-free verification required)."
    return f"Infobip rejected the SMS: {desc or name}"


async def _send_sms_plivo(to_phone: str, body: str, keys: dict) -> Tuple[bool, Optional[str]]:
    """Send an SMS via Plivo. Returns (success, error_message)."""
    auth_id, auth_token, src = _plivo_creds(keys)
    if not auth_id or not auth_token:
        logger.info("Plivo not configured — skipping SMS to %s", to_phone)
        return False, "Plivo is not configured (set Auth ID and Auth Token in admin)"
    if not src:
        return False, "Plivo sender number is not configured (set a registered 10DLC/Toll-Free number in admin)"
    if not to_phone.strip().startswith("+"):
        return False, "Number must be in E.164 format, e.g. +14155551234"
    try:
        async with httpx.AsyncClient(timeout=10.0, auth=(auth_id, auth_token)) as http:
            r = await http.post(
                f"https://api.plivo.com/v1/Account/{auth_id}/Message/",
                json={"src": src, "dst": to_phone.strip(), "text": body[:1500]},
                headers={"Content-Type": "application/json"},
            )
        if r.status_code != 202:
            logger.warning("Plivo SMS failed %s: %s", r.status_code, r.text[:400])
            err_msg = f"Plivo error {r.status_code}"
            try:
                data = r.json()
                p_message = data.get("error") or data.get("message") or ""
                if p_message:
                    err_msg = f"Plivo: {p_message}"
            except Exception:
                pass
            return False, err_msg
        logger.info("Plivo SMS sent to %s", to_phone)
        return True, None
    except Exception as e:
        logger.warning("Plivo SMS error: %s", e)
        return False, f"Plivo connection error: {e}"


async def _send_sms_dispatch(to_phone: str, body: str, keys: dict, verify_delivery: bool = False) -> Tuple[bool, Optional[str]]:
    """Send via the admin-selected provider (Infobip default), with fallback to the other."""
    provider = (keys.get("sms_provider") or "infobip").lower()
    order = ["infobip", "plivo"] if provider != "plivo" else ["plivo", "infobip"]
    last_err = None
    for p in order:
        if p == "infobip":
            base, api_key, sender = _infobip_cfg(keys)
            if base and api_key and sender:
                ok, err = await _send_sms_infobip(to_phone, body, keys, verify_delivery=verify_delivery)
                if ok:
                    return True, None
                last_err = err
        elif p == "plivo":
            auth_id, auth_token, src = _plivo_creds(keys)
            if auth_id and auth_token and src:
                ok, err = await _send_sms_plivo(to_phone, body, keys)
                if ok:
                    return True, None
                last_err = err
    return False, last_err or "No SMS provider is configured"


async def _send_sms(to_phone: str, body: str, verify_delivery: bool = False) -> Tuple[bool, Optional[str]]:
    """Unified SMS sender. Provider selectable in admin (sms_provider, Infobip default).
    Returns (success, error_message)."""
    if not to_phone:
        return False, "Phone number not provided"
    keys = await _get_integration_keys()
    if not keys.get("enable_sms_notifications", True):
        return False, "SMS notifications are disabled in admin settings"
    return await _send_sms_dispatch(to_phone, body, keys, verify_delivery=verify_delivery)


async def _send_sms_now(to_phone: str, body: str) -> Tuple[bool, Optional[str]]:
    """Admin broadcast SMS sender — ignores the enable_sms_notifications toggle."""
    if not to_phone:
        return False, "Phone number not provided"
    keys = await _get_integration_keys()
    return await _send_sms_dispatch(to_phone, body, keys)


async def _run_sms_campaign(campaign_id: str, phones: List[str], body: str):
    """Background worker: send an SMS campaign, updating counters."""
    sent = 0
    failed = 0
    for ph in phones:
        try:
            ok, _ = await _send_sms_now(ph, body)
        except Exception as ex:
            logger.warning("SMS campaign %s error to %s: %s", campaign_id, ph, ex)
            ok = False
        if ok:
            sent += 1
        else:
            failed += 1
        if (sent + failed) % 10 == 0:
            await db.sms_campaigns.update_one({"campaign_id": campaign_id},
                                              {"$set": {"sent": sent, "failed": failed}})
    await db.sms_campaigns.update_one(
        {"campaign_id": campaign_id},
        {"$set": {"sent": sent, "failed": failed, "status": "completed",
                  "completed_at": datetime.now(timezone.utc).isoformat()}},
    )
    logger.info("SMS campaign %s completed: %s sent, %s failed", campaign_id, sent, failed)



async def _send_web_push_one(subscription: Dict[str, Any], payload: Dict[str, Any], vapid_priv: str, vapid_subject: str) -> bool:
    """Send a single web push. Returns True on success."""
    if not _PUSH_AVAILABLE:
        return False
    try:
        # pywebpush is synchronous — run in a thread so we don't block the loop
        await asyncio.to_thread(
            webpush,
            subscription_info={
                "endpoint": subscription["endpoint"],
                "keys": {"p256dh": subscription["p256dh"], "auth": subscription["auth"]},
            },
            data=json.dumps(payload),
            vapid_private_key=vapid_priv,
            vapid_claims={"sub": vapid_subject if vapid_subject.startswith("mailto:") else f"mailto:{vapid_subject}"},
        )
        return True
    except WebPushException as e:
        # 404/410 = subscription expired/invalid → caller should delete it
        status = getattr(getattr(e, "response", None), "status_code", None)
        logger.info("WebPush failed (status=%s) for %s: %s", status, subscription.get("endpoint", "")[:50], e)
        if status in (404, 410):
            try:
                await db.push_subscriptions.delete_one({"endpoint": subscription["endpoint"]})
            except Exception:
                pass
        return False
    except Exception as e:
        logger.warning("WebPush unexpected error: %s", e)
        return False


async def _send_web_push(user_id: str, title: str, body: str, url: Optional[str] = None) -> int:
    """Send web push to all of a user's subscribed devices. Returns count sent."""
    if not _PUSH_AVAILABLE:
        return 0
    keys = await _get_integration_keys()
    if not keys.get("enable_push_notifications", True):
        return 0
    vapid_priv = keys.get("vapid_private_key")
    vapid_subject = keys.get("vapid_subject_email") or "admin@handyhub.com"
    if not vapid_priv:
        logger.info("VAPID private key not set — skipping push for %s", user_id)
        return 0
    subs = await db.push_subscriptions.find({"user_id": user_id}, {"_id": 0}).to_list(50)
    if not subs:
        return 0
    payload = {"title": title, "body": body, "url": url or "/", "ts": int(datetime.now(timezone.utc).timestamp() * 1000)}
    sent = 0
    for s in subs:
        ok = await _send_web_push_one(s, payload, vapid_priv, vapid_subject)
        if ok:
            sent += 1
    return sent


async def notify_user(
    user_id: str,
    notification_type: str,
    title: str,
    message: str,
    related_id: Optional[str] = None,
    related_type: Optional[str] = None,
    channels: Optional[List[str]] = None,
):
    """Multi-channel notification: in-app + email + SMS + push + telegram (best-effort).
    Honours the recipient's `notification_prefs` (opt-out model: a channel is on
    unless the user set it to False). In-app is always delivered so nothing is lost."""
    channels = channels or ["inapp", "email", "sms", "push", "telegram"]
    # 1. In-app (always — this is the notification center, not a push)
    if "inapp" in channels:
        try:
            await create_notification(user_id, notification_type, title, message, related_id, related_type)
        except Exception as e:
            logger.warning("In-app notification failed for %s: %s", user_id, e)
    # Load recipient once (contact info + channel prefs)
    try:
        user_doc = await db.users.find_one(
            {"user_id": user_id},
            {"_id": 0, "email": 1, "phone": 1, "role": 1, "telegram_chat_id": 1, "notification_prefs": 1},
        )
    except Exception:
        user_doc = None
    if not user_doc:
        return
    prefs = user_doc.get("notification_prefs") or {}
    def _wants(ch: str) -> bool:
        return prefs.get(ch, True) is not False
    # Build an absolute deep link to the task/booking so recipients can tap
    # straight through to accept/confirm it.
    link = None
    reply_to = None
    _is_staff = user_doc.get("role") in ("admin", "moderator", "support")
    if related_id and related_type in ("task", "booking"):
        try:
            _keys = await _get_integration_keys()
            _base = (_keys.get("app_base_url") or "").strip().rstrip("/") or "https://ono-fix.com"
        except Exception:
            _base = "https://ono-fix.com"
        link = f"{_base}/task-detail?id={related_id}"
    elif related_type == "chat":
        _keys = {}
        try:
            _keys = await _get_integration_keys()
            _base = (_keys.get("app_base_url") or "").strip().rstrip("/") or "https://ono-fix.com"
        except Exception:
            _base = "https://ono-fix.com"
        if _is_staff and related_id:
            # Staff opening a chat notification go straight to the admin chat
            # with that client.
            link = f"{_base}/admin-chat?user_id={related_id}"
        else:
            link = f"{_base}/support-chat"
            # Replies to the chat email are routed back into the chat.
            reply_to = (_keys.get("chat_reply_address") or "").strip() or None
    if "email" in channels and _wants("email") and user_doc.get("email"):
        if related_type == "chat" and reply_to:
            email_body = f"{message}\n\nJust reply to this email to answer, or open the chat: {link}"
        else:
            email_body = message if not link else f"{message}\n\nOpen it here: {link}"
        asyncio.create_task(_send_email(user_doc["email"], title, email_body, reply_to=reply_to))
    if "sms" in channels and _wants("sms") and user_doc.get("phone"):
        sms_body = f"{title}: {message}" if not link else f"{title}: {message} {link}"
        asyncio.create_task(_send_sms(user_doc["phone"], sms_body))
    # Web push — fire-and-forget; routes notification to /notifications by default
    if "push" in channels and _wants("push"):
        if related_type == "chat":
            push_url = f"/admin-chat?user_id={related_id}" if (_is_staff and related_id) else "/support-chat"
        else:
            push_url = f"/task-detail?id={related_id}" if link else None
        asyncio.create_task(_send_web_push(user_id, title, message, push_url))
    if "telegram" in channels and _wants("telegram") and user_doc.get("telegram_chat_id"):
        tg_msg = f"<b>{title}</b>\n{message}"
        if link:
            tg_msg += f"\n\n👉 <a href=\"{link}\">Open the task</a>"
        asyncio.create_task(send_telegram_notification(str(user_doc["telegram_chat_id"]), tg_msg))


# ==================== NOTIFICATION ROUTES ====================
# ==================== NOTIFICATION ROUTES ====================

_NOTIF_CHANNELS = ["email", "sms", "push", "telegram"]


def _pref_on(doc: Optional[dict], ch: str) -> bool:
    """Channel enabled for a user doc (opt-out: missing = enabled)."""
    return ((doc or {}).get("notification_prefs") or {}).get(ch, True) is not False


@api_router.get("/users/notification-prefs")
async def get_notification_prefs(current_user: User = Depends(get_current_user)):
    """Return the user's channel switches. Missing = enabled (opt-out model)."""
    u = await db.users.find_one({"user_id": current_user.user_id}, {"_id": 0, "notification_prefs": 1})
    prefs = (u or {}).get("notification_prefs") or {}
    return {ch: (prefs.get(ch, True) is not False) for ch in _NOTIF_CHANNELS}


@api_router.put("/users/notification-prefs")
async def update_notification_prefs(payload: Dict[str, Any] = Body(...), current_user: User = Depends(get_current_user)):
    """Update channel switches. Body: any subset of {email,sms,push,telegram: bool}."""
    u = await db.users.find_one({"user_id": current_user.user_id}, {"_id": 0, "notification_prefs": 1})
    current = (u or {}).get("notification_prefs")
    if not isinstance(current, dict):
        current = {}
    changed = False
    for ch in _NOTIF_CHANNELS:
        if ch in payload:
            current[ch] = bool(payload[ch])
            changed = True
    if not changed:
        raise HTTPException(status_code=400, detail="No valid channels provided")
    # Set the whole object (avoids MongoDB errors when notification_prefs was null).
    await db.users.update_one({"user_id": current_user.user_id}, {"$set": {"notification_prefs": current}})
    return {ch: (current.get(ch, True) is not False) for ch in _NOTIF_CHANNELS}



@api_router.get("/notifications")
async def get_notifications(
    unread_only: bool = False,
    limit: int = 50,
    current_user: User = Depends(get_current_user)
):
    """Get user's notifications"""
    query = {"user_id": current_user.user_id}
    if unread_only:
        query["is_read"] = False

    notifications = await db.notifications.find(query, {"_id": 0}).sort("created_at", -1).to_list(limit)
    return notifications

@api_router.get("/notifications/unread-count")
async def get_unread_notification_count(current_user: User = Depends(get_current_user)):
    """Get count of unread notifications"""
    count = await db.notifications.count_documents({
        "user_id": current_user.user_id,
        "is_read": False
    })
    return {"unread_count": count}

@api_router.put("/notifications/{notification_id}/read")
async def mark_notification_read(notification_id: str, current_user: User = Depends(get_current_user)):
    """Mark a notification as read"""
    result = await db.notifications.update_one(
        {"notification_id": notification_id, "user_id": current_user.user_id},
        {"$set": {"is_read": True}}
    )
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Notification not found")
    return {"message": "Notification marked as read"}

@api_router.put("/notifications/read-all")
async def mark_all_notifications_read(current_user: User = Depends(get_current_user)):
    """Mark all notifications as read"""
    await db.notifications.update_many(
        {"user_id": current_user.user_id, "is_read": False},
        {"$set": {"is_read": True}}
    )
    return {"message": "All notifications marked as read"}

@api_router.delete("/notifications/{notification_id}")
async def delete_notification(notification_id: str, current_user: User = Depends(get_current_user)):
    """Delete a notification"""
    result = await db.notifications.delete_one({
        "notification_id": notification_id,
        "user_id": current_user.user_id
    })
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Notification not found")
    return {"message": "Notification deleted"}

# ==================== CHAT CONVERSATION ROUTES ====================

@api_router.get("/conversations")
async def get_conversations(current_user: User = Depends(get_current_user)):
    """Get all conversations (grouped by other user)"""
    # Get all messages involving current user
    pipeline = [
        {"$match": {"$or": [
            {"from_user_id": current_user.user_id},
            {"to_user_id": current_user.user_id}
        ]}},
        {"$sort": {"created_at": -1}},
        {"$group": {
            "_id": {
                "$cond": [
                    {"$eq": ["$from_user_id", current_user.user_id]},
                    "$to_user_id",
                    "$from_user_id"
                ]
            },
            "last_message": {"$first": "$$ROOT"},
            "unread_count": {
                "$sum": {
                    "$cond": [
                        {"$and": [
                            {"$eq": ["$to_user_id", current_user.user_id]},
                            {"$eq": ["$read", False]}
                        ]},
                        1,
                        0
                    ]
                }
            }
        }}
    ]

    conversations = await db.messages.aggregate(pipeline).to_list(50)

    # Enrich with user info
    result = []
    for conv in conversations:
        other_user_id = conv["_id"]
        other_user = await db.users.find_one(
            {"user_id": other_user_id},
            {"_id": 0, "password_hash": 0, "plain_password": 0}
        )
        if other_user:
            last_msg = conv["last_message"]
            del last_msg["_id"]
            result.append({
                "user": other_user,
                "last_message": last_msg,
                "unread_count": conv["unread_count"]
            })

    return JSONResponse(content=clean_bson(result))

@api_router.get("/conversations/{user_id}")
async def get_conversation_messages(
    user_id: str,
    limit: int = 100,
    current_user: User = Depends(get_current_user)
):
    """Get messages with a specific user"""
    messages = await db.messages.find(
        {"$or": [
            {"from_user_id": current_user.user_id, "to_user_id": user_id},
            {"from_user_id": user_id, "to_user_id": current_user.user_id}
        ]},
        {"_id": 0}
    ).sort("created_at", 1).to_list(limit)

    # Mark messages as read
    await db.messages.update_many(
        {"from_user_id": user_id, "to_user_id": current_user.user_id, "read": False},
        {"$set": {"read": True}}
    )

    return messages

# Authentication Routes
def _ci_email(email: str) -> Dict[str, Any]:
    """Case-insensitive exact-match query for an email (handles legacy mixed-case data)."""
    return {"email": {"$regex": f"^{re.escape((email or '').strip())}$", "$options": "i"}}

TERMS_VERSION = "2026-06-15"  # bump when Terms of Use change materially

COMPLETION_CONFIRMATION_VERSION = "2026-06-01"  # bump when the confirmation text changes
COMPLETION_CONFIRMATION_TEXT = (
    "I confirm that I have reviewed the completed work and that the agreed Scope of Work has been fully "
    "completed to my satisfaction. I confirm that I have no outstanding complaints or payment disputes "
    "regarding the completed work at this time. I have paid the final amount due under this Job Agreement. "
    "By confirming completion, I acknowledge that this Job Agreement has been completed and fully performed "
    "by the Service Provider, except for any rights or claims that cannot legally be waived."
)

# ─────────────────────────────────────────────────────────────────────────────
# Ono-Fix Service Provider Agreement (accepted separately by providers at signup)
# ─────────────────────────────────────────────────────────────────────────────
PROVIDER_AGREEMENT_VERSION = "1.1"
PROVIDER_AGREEMENT_EFFECTIVE_DATE = "June 1, 2026"
PROVIDER_AGREEMENT_TITLE = "Ono-Fix Service Provider Agreement"

# Authoritative canonical text stored by Ono-Fix (Section 36). The provider-facing
# app renders a matching version. This constant is hashed for the acceptance record.
PROVIDER_AGREEMENT_FULL_TEXT = (
    "ONO-FIX SERVICE PROVIDER AGREEMENT (Version 1.1, effective June 1, 2026, last updated June 15, 2026)\n"
    "This Service Provider Agreement is entered into between Nexus Security Solutions LLC, "
    "doing business as Ono-Fix ('Ono-Fix' or 'Platform'), and the Service Provider identified by "
    "the account under which this Agreement is electronically accepted. This Agreement is not an "
    "employment agreement.\n"
    "1. PURPOSE. Ono-Fix operates a technology marketplace that connects customers seeking home and "
    "property services with independent service providers. The Service Provider wishes to use the "
    "Platform to receive, review, accept, and perform service opportunities.\n"
    "2. INDEPENDENT SERVICE PROVIDER. To the extent permitted by law, the Service Provider operates an "
    "independently established business and provides services as an independent contractor, not as an "
    "employee, agent, partner, joint venturer, franchisee, or legal representative of Ono-Fix. The "
    "Service Provider may not bind Ono-Fix, incur obligations for Ono-Fix, or make warranties on its "
    "behalf. Actual worker classification is determined under applicable law.\n"
    "3. INDEPENDENT BUSINESS. The Service Provider operates an independent business, may serve other "
    "customers and platforms, may accept or decline opportunities, supplies its own tools, bears its own "
    "business expenses and taxes, and maintains its own registrations, licenses, permits, certifications, "
    "and insurance. No minimum number of jobs or schedule is required.\n"
    "4. NO GUARANTEE OF WORK. Ono-Fix does not guarantee any number of jobs, customers, revenue, hours, "
    "or earnings. Opportunities offered may vary based on customer preferences, location, availability, "
    "category, requirements, profile, policies, safety, licensing, and performance.\n"
    "5. ACCEPTANCE OF JOBS. The Service Provider is free to accept or decline requests. Once a Job is "
    "accepted, the Service Provider must perform it per the Job Service Agreement, approved Change Orders, "
    "Platform policies, and applicable law, and may not abandon it without reasonable cause.\n"
    "6. CUSTOMER (JOB) AGREEMENT. Each accepted Job is documented through an electronic Job Service "
    "Agreement between customer and Service Provider (address, scope, rates, minimums, materials, fees, "
    "payment authorization, estimated duration, Change Orders, final charges), incorporated into this "
    "Agreement for that Job.\n"
    "7. RATES. The Service Provider sets its labor rates and charges displayed through the Platform and "
    "must accurately disclose hourly rates, minimum charges, travel/service fees, material charges, and "
    "any fixed prices. The Service Provider may not charge a customer an amount different from the amount "
    "authorized through Ono-Fix.\n"
    "8. HOURLY SERVICES. For hourly services, the Service Provider must accurately record actual time and "
    "must not inflate hours, bill for time not worked, double-bill, bill unauthorized work, or submit "
    "false invoices. Estimated duration is not guaranteed.\n"
    "9. ADDITIONAL WORK. When additional work is needed, the Service Provider will, when practicable, "
    "document it, explain necessity, provide the rate/price, submit a Change Order, and obtain customer "
    "authorization before performing additional billable work. Emergency work follows the Job Agreement "
    "and applicable law.\n"
    "10. PAYMENT PROCESSING. All payments must be processed through payment methods and processors "
    "designated by Ono-Fix. The Service Provider authorizes Ono-Fix and its processor to receive, "
    "authorize, capture, refund, and reconcile payments, deduct disclosed Platform and processing fees, "
    "and remit payouts.\n"
    "11. PLATFORM FEES. For each Job, the Service Provider agrees to pay the Platform fee disclosed before "
    "or at acceptance. Platform Fee: a commission calculated as a percentage of the Job total (currently "
    "15%), disclosed before or at the time each Job is accepted. Ono-Fix may change fees prospectively on "
    "reasonable notice, subject to law.\n"
    "12. PROVIDER PAYOUTS. After collection of customer funds, applicable fees, processing charges, "
    "refunds, reserves, chargebacks, and authorized adjustments may be deducted before payout. Ono-Fix "
    "does not guarantee collection of every invoice unless it expressly agrees in a separate written "
    "payment-protection program, and may delay a payout to investigate fraud, disputes, chargebacks, or "
    "reversals.\n"
    "13. CUSTOMER NON-PAYMENT. Where legally permitted, Ono-Fix may retry payment, request another method, "
    "pursue collection, restrict the customer, and respond to chargebacks. The Service Provider will "
    "reasonably cooperate and provide documentation (photos, invoices, time records, communications, "
    "receipts, Change Orders, proof of completion).\n"
    "14. NO OFF-PLATFORM PAYMENTS. The Service Provider shall not circumvent Ono-Fix by accepting direct "
    "payment (cash, Venmo, Zelle, Cash App, checks, transfers, crypto, external links) for a Job "
    "originally introduced or booked through Ono-Fix, except conduct that cannot lawfully be restricted.\n"
    "15. CUSTOMER NON-CIRCUMVENTION. If an Ono-Fix-introduced customer requests future services directly, "
    "the Service Provider shall direct them to book through Ono-Fix during the restricted period of "
    "12 months, enforced only to the extent permitted by law.\n"
    "16. CUSTOMER INFORMATION. Customer information is confidential and may be used only to perform, "
    "document, and communicate about an accepted Job and to comply with law. The Service Provider shall "
    "not sell, misuse, or disclose it, or retain customer payment information.\n"
    "17. PROFESSIONAL PERFORMANCE. Services must be performed professionally, competently, safely, with "
    "reasonable care, per the agreed scope and applicable law. The Service Provider is responsible for its "
    "workmanship and for damage caused by its negligence or willful misconduct.\n"
    "18. LICENSES AND PERMITS. The Service Provider maintains all required licenses, permits, "
    "registrations, and certifications, will not perform work requiring a license it lacks, obtains "
    "required permits unless assigned otherwise, and promptly notifies Ono-Fix of any lapse.\n"
    "19. INSURANCE. The Service Provider maintains insurance required by law and appropriate to the "
    "services; Ono-Fix may require evidence before allowing certain work; failure may result in "
    "suspension.\n"
    "20. SAFETY. The Service Provider complies with safety laws and reasonable Platform safety "
    "requirements and will not knowingly perform illegal, unsafe, or unqualified work.\n"
    "21. PROPERTY DAMAGE. The Service Provider protects customer property, promptly reports material "
    "damage, and remains responsible for legally attributable damage caused by its negligence or willful "
    "misconduct.\n"
    "22. JOB DOCUMENTATION. The Service Provider may be required to document Jobs (photos, videos, "
    "timestamps, check-in/out) used for billing, quality, disputes, chargebacks, insurance, support, "
    "compliance, and fraud prevention, while respecting customer privacy.\n"
    "23. COMPLETION. Upon completion the Service Provider accurately records time and materials, "
    "identifies approved additional work, uploads documentation, submits the final invoice, and marks the "
    "Job complete only when contracted work is finished (or partial completion is documented).\n"
    "24. WARRANTIES. Any warranty the Service Provider offers must be accurately disclosed. Unless stated "
    "in writing, Ono-Fix does not provide a workmanship warranty for independent providers. Consumer "
    "rights that cannot be excluded are not limited.\n"
    "25. CUSTOMER COMPLAINTS. The Service Provider cooperates with complaint investigations and may be "
    "asked for evidence. Ono-Fix may temporarily restrict an account when reasonably necessary to protect "
    "customers, providers, the Platform, payments, or the public.\n"
    "26. PLATFORM INVESTIGATIONS. Ono-Fix may investigate suspected fraud, false billing, abuse, "
    "misconduct, off-platform payments, account sharing, misrepresentation, licensing/safety violations, "
    "record manipulation, and rewards abuse, with the Service Provider's reasonable cooperation.\n"
    "27. SUSPENSION. Ono-Fix may temporarily suspend access when reasonably necessary to investigate or "
    "prevent fraud, safety concerns, serious complaints, payment disputes, chargebacks, licensing or "
    "insurance issues, breach, unlawful conduct, or off-platform activity, with notice where practicable.\n"
    "28. TERMINATION. Either party may terminate on written notice, subject to surviving obligations. "
    "Ono-Fix may terminate immediately where permitted for fraud, falsified records, customer abuse, "
    "payment circumvention, serious unsafe work, loss of a required license, material breach, data "
    "misuse, or unlawful conduct. Accrued payment obligations survive.\n"
    "29. INDEMNIFICATION. To the maximum extent permitted by law, the Service Provider will defend, "
    "indemnify, and hold harmless Nexus Security Solutions LLC, Ono-Fix, and their owners, officers, "
    "employees, agents, and affiliates from third-party claims arising out of the Service Provider's "
    "negligence, willful misconduct, breach, legal violations, failure to maintain licenses or insurance, "
    "bodily injury or property damage it causes, unauthorized use of customer information, its own "
    "personnel, and its performance of services, except to the extent prohibited by law.\n"
    "30. ONO-FIX'S ROLE / DIVISION OF RESPONSIBILITY. Ono-Fix is a marketplace and technology and payment "
    "facilitation platform. Ono-Fix is responsible for the Platform, its own payment infrastructure, its "
    "own actions, and its own employees or contractors where applicable. The Service Provider is "
    "independently responsible for the performance of services, including its workmanship, licenses, "
    "permits, insurance, damage it causes, its own workers, taxes, safety, and the accuracy of its "
    "invoices. Except where expressly agreed in writing, Ono-Fix does not perform the physical services, "
    "supervise the means or methods, employ the Service Provider, or guarantee workmanship, results, job "
    "volume, customer satisfaction, or collection of every payment. Nothing excludes liability that "
    "cannot legally be excluded.\n"
    "31. LIMITATION OF LIABILITY. To the maximum extent permitted by law, Ono-Fix is not liable for "
    "indirect, incidental, special, consequential, exemplary, or punitive damages arising from the "
    "Service Provider's independent performance of services. To the maximum extent permitted by law, "
    "Ono-Fix's aggregate liability under this Agreement shall not exceed the Platform fees actually paid "
    "by the Service Provider to Ono-Fix during the six (6) months preceding the event giving rise to the "
    "claim. Limitations apply only to the extent permitted by law.\n"
    "32. NO EMPLOYMENT BENEFITS. The Service Provider is not entitled to salary, overtime, employee "
    "benefits, paid vacation, unemployment benefits, workers' compensation from Ono-Fix except as "
    "required by law, retirement benefits, or health insurance through Ono-Fix. Rights that cannot "
    "lawfully be waived are not waived.\n"
    "33. TAXES. The Service Provider is responsible for all applicable federal, state, and local taxes on "
    "amounts paid to it; Ono-Fix may issue required tax forms; the Service Provider maintains tax "
    "records.\n"
    "34. RECORDS AND AUDIT. The Service Provider maintains accurate Job records and provides reasonable "
    "documentation to resolve disputes, respond to chargebacks, meet processor requirements, investigate "
    "fraud, verify licensing, and comply with law.\n"
    "35. ELECTRONIC COMMUNICATIONS. The Service Provider agrees to receive electronically: job requests, "
    "agreements, invoices, payment notifications, policy updates, compliance, suspension, and termination "
    "notices, which may constitute written notice where permitted by law.\n"
    "36. ELECTRONIC SIGNATURE. Electronic acceptance constitutes an electronic signature to the extent "
    "permitted by law. Ono-Fix may retain provider name, account ID, date/time, IP address, device info "
    "where lawfully collected, Agreement version, acceptance, document hash, and related metadata. The "
    "electronic version stored by Ono-Fix is the authoritative version for Platform records.\n"
    "37. CONFIDENTIALITY. The Service Provider keeps confidential non-public Ono-Fix information "
    "(pricing, strategies, customer information, technology, processes, communications, financials); this "
    "survives termination as permitted by law.\n"
    "38. INTELLECTUAL PROPERTY. The Ono-Fix name, logo, software, Platform, designs, trademarks, and "
    "technology remain Ono-Fix's or its licensors' property. The Service Provider receives only a "
    "limited, revocable right to use the Platform for authorized purposes and may not copy, reverse "
    "engineer, or commercially exploit it except as permitted.\n"
    "39. PROVIDER REPRESENTATIONS. The Service Provider represents that all information provided is "
    "accurate and truthful (identity, business, licensing, insurance), it has authority to enter this "
    "Agreement, will comply with law, and will not submit false billing.\n"
    "40. PLATFORM POLICIES. The Service Provider complies with reasonable published Platform policies "
    "(safety, payments, communications, privacy, prohibited conduct, quality, fraud prevention, account "
    "security). Material changes are provided with appropriate notice where required.\n"
    "41. DISPUTE RESOLUTION. The parties will attempt in good faith to resolve disputes through written "
    "notice and direct communication before litigation.\n"
    "42. GOVERNING LAW. This Agreement is governed by the law applicable to the relationship and "
    "transaction, without regard to conflict-of-law principles and subject to mandatory applicable law. "
    "Nothing waives mandatory statutory rights.\n"
    "43. SEVERABILITY. If any provision is invalid or unenforceable, the remainder remains effective, and "
    "an invalid provision is modified to the minimum extent necessary where permitted.\n"
    "44. NO WAIVER. Failure to enforce a provision immediately is not a waiver of later enforcement.\n"
    "45. ASSIGNMENT. The Service Provider may not assign this Agreement without Ono-Fix's written consent "
    "except as required by law; Ono-Fix may assign to an affiliate, successor, or acquirer.\n"
    "46. ENTIRE AGREEMENT. This Agreement, the Platform Terms, provider policies, and accepted Job "
    "Agreements constitute the agreement between the parties on this subject; Job-specific terms control "
    "for the specific Job.\n"
    "47. SURVIVAL. Payment obligations, confidentiality, customer information, intellectual property, "
    "indemnification, dispute resolution, limitation of liability, records, and provisions that by their "
    "nature should survive, survive termination.\n"
    "48. CHARGEBACK RESPONSIBILITY, SET-OFF & FUND RETENTION. (48.1) The Service Provider accepts full "
    "financial responsibility for all payment chargebacks, credit card disputes, unauthorized "
    "transactions, or ACH reversals initiated by Clients relating to services offered or billed through "
    "the Platform. (48.2) If a Client initiates a chargeback, refund request, or payment reversal, or if "
    "Finix Payments, Inc. (or any successor payment processor) debits funds from Ono-Fix or Nexus "
    "Security Solutions LLC corresponding to the Service Provider's transaction, Ono-Fix reserves the "
    "immediate right to: deduct the full chargeback amount plus applicable administrative dispute fees "
    "($30.00+ per occurrence) from the Service Provider's pending or future payouts; debit the Service "
    "Provider's designated bank account via ACH for any outstanding negative balance; and withhold "
    "payouts or impose a temporary hold (Rolling Reserve) on the Service Provider's account funds for up "
    "to 120 calendar days to cover potential chargebacks or dispute exposures. (48.3) The Service "
    "Provider agrees to maintain and promptly supply clear proof of service completion (signed work "
    "completion receipts, before-and-after photographic evidence, timestamped location logs, and written "
    "client approvals) within 48 hours of a dispute notice.\n"
    "49. INDEPENDENT CONTRACTOR STATUS & NON-PARTY ROLE. (49.1) The Service Provider acts solely as an "
    "independent contractor using its own tools, skills, and judgment; Ono-Fix is not an employer, joint "
    "venturer, partner, or agent. (49.2) Ono-Fix is strictly not a party to any contract or transaction "
    "between a Client and the Service Provider and assumes no responsibility or liability for the "
    "quality, safety, legality, timeliness, or adequacy of services; any personal injury, property loss, "
    "or material damage caused directly or indirectly by the Service Provider; or any misrepresentation, "
    "breach, or failure to complete requested work. Nothing excludes liability that cannot lawfully be "
    "excluded.\n"
    "50. ACCOUNT SUSPENSION & TERMINATION (ADDENDUM). Ono-Fix reserves the right, at its sole and "
    "absolute discretion, to suspend, limit, restrict, or permanently terminate the Service Provider's "
    "account and access at any time, with or without prior notice, subject to protections required by "
    "law, including for excessive chargeback rates or fraud risk, abusive or harmful conduct toward "
    "Clients, other providers, or Platform staff, or failure to supply required verification "
    "documentation (KYC/AML checks).\n"
    "51. 24-HOUR ADVANCE CHARGE LIMIT. The Service Provider is strictly prohibited from collecting "
    "payment or authorizing credit card charges more than twenty-four (24) hours prior to the actual "
    "physical commencement or delivery of the requested services, unless explicitly authorized in "
    "advance under a separate written agreement approved by Ono-Fix and its processing partners.\n"
    "52. ACKNOWLEDGMENT. Before accepting Jobs, the Service Provider has had the opportunity to review "
    "this Agreement, ask questions, obtain independent legal advice, and provide accurate business, "
    "licensing, and insurance information, and is responsible for determining whether operating as an "
    "independent contractor is appropriate.\n"
    "53. ELECTRONIC ACCEPTANCE. By checking the acceptance boxes and creating a provider account, the "
    "Service Provider: (a) has read, understands, and agrees to this Agreement; (b) understands it is "
    "responsible for complying with all applicable licensing, insurance, tax, safety, and legal "
    "requirements; and (c) understands it is not an employee of Ono-Fix unless applicable law determines "
    "otherwise. Ono-Fix records the acceptance with date/time, IP address, Agreement version, and "
    "document hash.\n"
)
PROVIDER_AGREEMENT_HASH = hashlib.sha256(PROVIDER_AGREEMENT_FULL_TEXT.encode("utf-8")).hexdigest()


def _client_ip(request: Optional[Request]) -> Optional[str]:
    """Best-effort client IP (respects x-forwarded-for behind the ingress/proxy)."""
    if not request:
        return None
    fwd = request.headers.get("x-forwarded-for") or ""
    return (fwd.split(",")[0].strip() if fwd else None) or (request.client.host if request.client else None)


async def _record_terms_acceptance(user_id: str, email: str, role: str, request: Optional[Request], source: str):
    """Immutable audit row proving a user accepted a specific Terms version (date/time/IP/UA)."""
    try:
        await db.terms_acceptances.insert_one({
            "acceptance_id": f"tos_{uuid.uuid4().hex[:16]}",
            "user_id": user_id,
            "email": email,
            "role": role,
            "terms_version": TERMS_VERSION,
            "accepted_at": datetime.now(timezone.utc),
            "ip": _client_ip(request),
            "user_agent": (request.headers.get("user-agent") if request else None),
            "source": source,  # registration | reaccept | google
        })
    except Exception as ex:
        logger.warning("terms acceptance record failed for %s: %s", user_id, ex)


@api_router.get("/terms/version")
async def get_terms_version():
    """Public: current Terms of Use version + effective date (for the app to display/compare)."""
    return {"version": TERMS_VERSION, "effective_date": "June 1, 2026", "last_updated": "June 15, 2026"}


@api_router.post("/terms/accept")
async def accept_terms(request: Request = None, current_user: User = Depends(get_current_user)):
    """Logged-in user (re-)accepts the current Terms version — records a fresh audit row."""
    now = datetime.now(timezone.utc)
    await db.users.update_one({"user_id": current_user.user_id}, {"$set": {
        "accepted_terms_at": now,
        "accepted_terms_version": TERMS_VERSION,
        "accepted_terms_ip": _client_ip(request),
    }})
    await _record_terms_acceptance(current_user.user_id, current_user.email, str(current_user.role), request, "reaccept")
    return {"ok": True, "version": TERMS_VERSION, "accepted_at": now.isoformat()}


async def _record_provider_agreement_acceptance(user_id: str, email: str, request: Optional[Request], source: str):
    """Immutable audit row proving a provider accepted a specific Service Provider Agreement
    version (date/time/IP/UA/document hash)."""
    try:
        await db.provider_agreement_acceptances.insert_one({
            "acceptance_id": f"spa_{uuid.uuid4().hex[:16]}",
            "user_id": user_id,
            "email": email,
            "agreement_version": PROVIDER_AGREEMENT_VERSION,
            "document_hash": PROVIDER_AGREEMENT_HASH,
            "accepted_at": datetime.now(timezone.utc),
            "ip": _client_ip(request),
            "user_agent": (request.headers.get("user-agent") if request else None),
            "source": source,  # registration | reaccept
        })
    except Exception as ex:
        logger.warning("provider agreement acceptance record failed for %s: %s", user_id, ex)


@api_router.get("/provider-agreement/version")
async def get_provider_agreement_version():
    """Public: current Service Provider Agreement version, effective date, and document hash."""
    return {
        "version": PROVIDER_AGREEMENT_VERSION,
        "effective_date": PROVIDER_AGREEMENT_EFFECTIVE_DATE,
        "title": PROVIDER_AGREEMENT_TITLE,
        "document_hash": PROVIDER_AGREEMENT_HASH,
    }


@api_router.post("/provider-agreement/accept")
async def accept_provider_agreement(request: Request = None, current_user: User = Depends(get_current_user)):
    """Logged-in provider (re-)accepts the current Service Provider Agreement version."""
    if current_user.role not in [UserRole.PROVIDER, UserRole.ADMIN]:
        raise HTTPException(status_code=403, detail="Only providers accept the Service Provider Agreement")
    now = datetime.now(timezone.utc)
    await db.users.update_one({"user_id": current_user.user_id}, {"$set": {
        "accepted_provider_agreement_at": now,
        "accepted_provider_agreement_version": PROVIDER_AGREEMENT_VERSION,
        "accepted_provider_agreement_hash": PROVIDER_AGREEMENT_HASH,
        "accepted_provider_agreement_ip": _client_ip(request),
        "accepted_provider_agreement_user_agent": (request.headers.get("user-agent") if request else None),
    }})
    await _record_provider_agreement_acceptance(current_user.user_id, current_user.email, request, "reaccept")
    return {"ok": True, "version": PROVIDER_AGREEMENT_VERSION, "accepted_at": now.isoformat()}


@api_router.post("/tasks/{task_id}/confirm-completion")
async def confirm_completion(task_id: str, request: Request = None, current_user: User = Depends(get_current_user)):
    """Client confirms the work is completed (no complaints/disputes). Stores an IMMUTABLE
    evidence record (version/text/date/time/IP/UA) in completion_confirmations, mirroring
    Terms acceptance, and flags the booking/task."""
    booking = await db.bookings.find_one({"booking_id": task_id}, {"_id": 0}) \
        or await db.bookings.find_one({"task_id": task_id}, {"_id": 0}) \
        or await db.tasks.find_one({"task_id": task_id}, {"_id": 0})
    if not booking:
        raise HTTPException(status_code=404, detail="Task not found")
    client_id = booking.get("client_id") or booking.get("user_id")
    if client_id and client_id != current_user.user_id and current_user.role not in [UserRole.ADMIN, UserRole.MODERATOR]:
        raise HTTPException(status_code=403, detail="Only the client can confirm completion")

    now = datetime.now(timezone.utc)
    bid = booking.get("booking_id")
    tid = booking.get("task_id")
    record = {
        "confirmation_id": f"cc_{uuid.uuid4().hex[:16]}",
        "booking_id": bid,
        "task_id": tid,
        "client_id": current_user.user_id,
        "client_email": current_user.email,
        "confirmation_version": COMPLETION_CONFIRMATION_VERSION,
        "confirmation_text": COMPLETION_CONFIRMATION_TEXT,
        "confirmed_at": now,
        "ip": _client_ip(request),
        "user_agent": (request.headers.get("user-agent") if request else None),
    }
    await db.completion_confirmations.insert_one(dict(record))
    flag = {
        "completion_confirmed": True,
        "completion_confirmed_at": now,
        "completion_confirmed_ip": _client_ip(request),
        "completion_confirmation_version": COMPLETION_CONFIRMATION_VERSION,
    }
    if bid:
        await db.bookings.update_one({"booking_id": bid}, {"$set": flag})
    if tid:
        await db.tasks.update_one({"task_id": tid}, {"$set": flag})
    return {"ok": True, "confirmation_id": record["confirmation_id"], "confirmed_at": now.isoformat()}


@api_router.get("/admin/users/{user_id}/terms-pdf")
async def admin_terms_acceptance_pdf(user_id: str, current_user: User = Depends(require_admin)):
    """Admin: download a user's Terms-of-Use acceptance record (version/date/time/IP) as a PDF."""
    import io
    from reportlab.pdfgen import canvas as _canvas
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.units import inch

    user = await db.users.find_one({"user_id": user_id}, {"_id": 0})
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    rows = await db.terms_acceptances.find({"user_id": user_id}, {"_id": 0}).sort("accepted_at", 1).to_list(200)

    def _fmt(dt):
        if not dt:
            return "—"
        try:
            return dt.strftime("%Y-%m-%d %H:%M:%S UTC") if hasattr(dt, "strftime") else str(dt)
        except Exception:
            return str(dt)

    buf = io.BytesIO()
    c = _canvas.Canvas(buf, pagesize=letter)
    W, H = letter
    y = H - inch

    def line(text, size=10, bold=False, dy=16, color=(0.1, 0.1, 0.1), indent=0):
        nonlocal y
        if y < inch:
            c.showPage(); y = H - inch
        c.setFillColorRGB(*color)
        c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        c.drawString(inch + indent, y, str(text)[:110])
        y -= dy

    c.setFillColorRGB(0.03, 0.15, 0.35)
    c.rect(0, H - 0.7 * inch, W, 0.7 * inch, fill=1, stroke=0)
    c.setFillColorRGB(1, 1, 1)
    c.setFont("Helvetica-Bold", 16)
    c.drawString(inch, H - 0.47 * inch, "Ono-Fix — Terms of Use Acceptance Record")
    y = H - inch - 6

    line("Operated by Nexus Security Solutions LLC", 9, color=(0.4, 0.4, 0.4))
    line(f"Generated: {_fmt(datetime.now(timezone.utc))}  •  By admin: {current_user.email}", 9, color=(0.4, 0.4, 0.4), dy=22)

    line("User", 12, bold=True)
    line(f"Name: {user.get('name') or '—'}")
    line(f"Email: {user.get('email') or '—'}")
    line(f"Role: {user.get('role') or '—'}")
    line(f"User ID: {user_id}", dy=22)

    line("Current recorded acceptance", 12, bold=True)
    line(f"Terms version: {user.get('accepted_terms_version') or '—'}")
    line(f"Accepted at: {_fmt(user.get('accepted_terms_at'))}")
    line(f"IP address: {user.get('accepted_terms_ip') or '—'}")
    ua = user.get('accepted_terms_user_agent') or '—'
    line(f"Device / User-Agent: {ua}", dy=24)

    line(f"Acceptance audit trail ({len(rows)} record{'s' if len(rows) != 1 else ''})", 12, bold=True)
    if not rows:
        line("No audit records found.", 10, color=(0.5, 0.5, 0.5))
    for i, r in enumerate(rows, 1):
        line(f"{i}. {_fmt(r.get('accepted_at'))}", 10, bold=True, dy=14)
        line(f"version {r.get('terms_version') or '—'}  •  source: {r.get('source') or '—'}  •  IP: {r.get('ip') or '—'}", 9, color=(0.3, 0.3, 0.3), indent=14, dy=13)
        line(f"UA: {(r.get('user_agent') or '—')}", 8, color=(0.5, 0.5, 0.5), indent=14, dy=16)

    y -= 6
    line("This record is generated from Ono-Fix system logs and reflects the electronic acceptance", 8, color=(0.45, 0.45, 0.45), dy=11)
    line("of the Ono-Fix Terms of Use by the identified user, including timestamp and IP address.", 8, color=(0.45, 0.45, 0.45), dy=11)

    c.showPage()
    c.save()
    buf.seek(0)
    fname = f"terms-acceptance-{user_id}.pdf"
    return StreamingResponse(buf, media_type="application/pdf",
                             headers={"Content-Disposition": f'attachment; filename="{fname}"'})


@api_router.get("/admin/users/{user_id}/provider-agreement-pdf")
async def admin_provider_agreement_pdf(user_id: str, current_user: User = Depends(require_admin)):
    """Admin: download a provider's Service Provider Agreement acceptance record
    (version/date/time/IP/UA/document hash) as a PDF."""
    import io
    from reportlab.pdfgen import canvas as _canvas
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.units import inch

    user = await db.users.find_one({"user_id": user_id}, {"_id": 0})
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    rows = await db.provider_agreement_acceptances.find({"user_id": user_id}, {"_id": 0}).sort("accepted_at", 1).to_list(200)

    def _fmt(dt):
        if not dt:
            return "—"
        try:
            return dt.strftime("%Y-%m-%d %H:%M:%S UTC") if hasattr(dt, "strftime") else str(dt)
        except Exception:
            return str(dt)

    buf = io.BytesIO()
    c = _canvas.Canvas(buf, pagesize=letter)
    W, H = letter
    y = H - inch

    def line(text, size=10, bold=False, dy=16, color=(0.1, 0.1, 0.1), indent=0):
        nonlocal y
        if y < inch:
            c.showPage(); y = H - inch
        c.setFillColorRGB(*color)
        c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        c.drawString(inch + indent, y, str(text)[:110])
        y -= dy

    c.setFillColorRGB(0.03, 0.15, 0.35)
    c.rect(0, H - 0.7 * inch, W, 0.7 * inch, fill=1, stroke=0)
    c.setFillColorRGB(1, 1, 1)
    c.setFont("Helvetica-Bold", 15)
    c.drawString(inch, H - 0.47 * inch, "Ono-Fix — Service Provider Agreement Acceptance")
    y = H - inch - 6

    line("Operated by Nexus Security Solutions LLC", 9, color=(0.4, 0.4, 0.4))
    line(f"Generated: {_fmt(datetime.now(timezone.utc))}  •  By admin: {current_user.email}", 9, color=(0.4, 0.4, 0.4), dy=22)

    line("Service Provider", 12, bold=True)
    line(f"Name: {user.get('name') or '—'}")
    line(f"Email: {user.get('email') or '—'}")
    line(f"Role: {user.get('role') or '—'}")
    line(f"User ID: {user_id}", dy=22)

    line("Current recorded acceptance", 12, bold=True)
    line(f"Agreement: {PROVIDER_AGREEMENT_TITLE}")
    line(f"Agreement version: {user.get('accepted_provider_agreement_version') or '—'}")
    line(f"Accepted at: {_fmt(user.get('accepted_provider_agreement_at'))}")
    line(f"IP address: {user.get('accepted_provider_agreement_ip') or '—'}")
    line(f"Document hash (SHA-256): {(user.get('accepted_provider_agreement_hash') or '—')[:64]}", 8, color=(0.3, 0.3, 0.3))
    ua = user.get('accepted_provider_agreement_user_agent') or '—'
    line(f"Device / User-Agent: {ua}", dy=24)

    line("Identity verification (Stripe Identity)", 12, bold=True)
    _idv = bool(user.get("identity_verified"))
    line(f"Status: {'VERIFIED' if _idv else (user.get('identity_status') or 'unverified')}",
         bold=True, color=((0.05, 0.5, 0.2) if _idv else (0.6, 0.2, 0.2)))
    line(f"Verified name (from government ID): {user.get('identity_verified_name') or '—'}")
    line(f"Verified at: {_fmt(user.get('identity_verified_at'))}")
    line(f"Method: {user.get('identity_verified_method') or '—'}", dy=24)

    line(f"Acceptance audit trail ({len(rows)} record{'s' if len(rows) != 1 else ''})", 12, bold=True)
    if not rows:
        line("No audit records found.", 10, color=(0.5, 0.5, 0.5))
    for i, r in enumerate(rows, 1):
        line(f"{i}. {_fmt(r.get('accepted_at'))}", 10, bold=True, dy=14)
        line(f"version {r.get('agreement_version') or '—'}  •  source: {r.get('source') or '—'}  •  IP: {r.get('ip') or '—'}", 9, color=(0.3, 0.3, 0.3), indent=14, dy=13)
        line(f"hash: {(r.get('document_hash') or '—')[:48]}", 8, color=(0.5, 0.5, 0.5), indent=14, dy=13)
        line(f"UA: {(r.get('user_agent') or '—')}", 8, color=(0.5, 0.5, 0.5), indent=14, dy=16)

    y -= 6
    line("This record reflects the electronic acceptance of the Ono-Fix Service Provider Agreement", 8, color=(0.45, 0.45, 0.45), dy=11)
    line("by the identified provider, including timestamp, IP address, version, and document hash.", 8, color=(0.45, 0.45, 0.45), dy=11)

    c.showPage()
    c.save()
    buf.seek(0)
    fname = f"provider-agreement-{user_id}.pdf"
    return StreamingResponse(buf, media_type="application/pdf",
                             headers={"Content-Disposition": f'attachment; filename="{fname}"'})


@api_router.post("/auth/register")
async def register(user_data: UserRegister, request: Request = None):
    # Require accepted_terms
    if not user_data.accepted_terms:
        raise HTTPException(status_code=400, detail="You must accept the Terms of Use and Privacy Policy to register")
    # Providers must additionally accept the Service Provider Agreement
    if user_data.role == UserRole.PROVIDER and not user_data.accepted_provider_agreement:
        raise HTTPException(status_code=400, detail="You must accept the Service Provider Agreement to register as a provider")
    # Normalize email (store lowercased for consistency)
    reg_email = (user_data.email or "").strip().lower()
    # Check if user exists (case-insensitive)
    existing_user = await db.users.find_one(_ci_email(reg_email))
    if existing_user:
        raise HTTPException(status_code=400, detail="Email already registered")

    # Create user (unverified email)
    user_id = f"user_{uuid.uuid4().hex[:12]}"
    user = User(
        user_id=user_id,
        email=reg_email,
        name=user_data.name,
        role=user_data.role,
        phone=user_data.phone,
        password_hash=hash_password(user_data.password)
    )

    user_dict = user.dict()
    user_dict["plain_password"] = user_data.password
    user_dict["accepted_terms_at"] = datetime.now(timezone.utc)
    user_dict["accepted_terms_version"] = TERMS_VERSION
    user_dict["accepted_terms_ip"] = _client_ip(request)
    user_dict["accepted_terms_user_agent"] = (request.headers.get("user-agent") if request else None)
    user_dict["email_verified"] = False
    # Notifications: both clients and providers start opt-out (channels ON) so
    # they receive chat messages and order updates. Users can mute in settings.
    user_dict["notification_prefs"] = {}

    await db.users.insert_one(user_dict)
    await _record_terms_acceptance(user_id, reg_email, str(user_data.role), request, "registration")
    # Provider Agreement acceptance (providers only)
    if user_data.role == UserRole.PROVIDER and user_data.accepted_provider_agreement:
        now_spa = datetime.now(timezone.utc)
        await db.users.update_one({"user_id": user_id}, {"$set": {
            "accepted_provider_agreement_at": now_spa,
            "accepted_provider_agreement_version": PROVIDER_AGREEMENT_VERSION,
            "accepted_provider_agreement_hash": PROVIDER_AGREEMENT_HASH,
            "accepted_provider_agreement_ip": _client_ip(request),
            "accepted_provider_agreement_user_agent": (request.headers.get("user-agent") if request else None),
        }})
        await _record_provider_agreement_acceptance(user_id, reg_email, request, "registration")

    # Loyalty: link this new user to their referrer (if a valid referral code was used)
    ref_code = (user_data.referral_code or "").strip().upper()
    if ref_code:
        try:
            referrer = await db.users.find_one({"referral_code": ref_code}, {"_id": 0, "user_id": 1})
            if referrer and referrer["user_id"] != user_id:
                await db.users.update_one({"user_id": user_id}, {"$set": {"referred_by": referrer["user_id"]}})
                await db.referrals.insert_one({
                    "referral_id": f"ref_{uuid.uuid4().hex[:12]}",
                    "referrer_id": referrer["user_id"],
                    "referred_id": user_id,
                    "total_spent": 0.0,
                    "status": "pending",
                    "bonus_awarded": False,
                    "created_at": datetime.now(timezone.utc),
                })
        except Exception:
            pass
    import random as _r
    code = f"{_r.randint(0, 999999):06d}"
    await db.email_verifications.delete_many(_ci_email(reg_email))
    await db.email_verifications.insert_one({
        "email": reg_email,
        "user_id": user_id,
        "code": code,
        "expires_at": datetime.now(timezone.utc) + timedelta(minutes=10),
        "created_at": datetime.now(timezone.utc),
        "attempts": 0,
    })
    try:
        await _send_email(
            reg_email,
            "Ono-Fix — Email Verification",
            f"Welcome to Ono-Fix!\n\nYour verification code is: {code}\n\nThis code expires in 10 minutes.\n\nIf you did not sign up, ignore this email."
        )
    except Exception:
        pass

    # Welcome email (role-based, admin-editable, respects its own on/off toggle)
    asyncio.create_task(_send_welcome_email(user_dict))

    # Create session
    session_token = f"session_{uuid.uuid4().hex}"
    session_data = {
        "user_id": user_id,
        "session_token": session_token,
        "expires_at": datetime.now(timezone.utc) + timedelta(days=7),
        "created_at": datetime.now(timezone.utc)
    }
    await db.user_sessions.insert_one(session_data)

    # Prepare user response - convert to dict and handle datetime serialization
    user_response = {
        "user_id": user.user_id,
        "email": user.email,
        "name": user.name,
        "role": user.role,
        "phone": user.phone,
        "picture": user.picture,
        "google_id": user.google_id,
        "telegram_chat_id": user.telegram_chat_id,
        "fcm_token": user.fcm_token,
        "is_blocked": user.is_blocked,
        "hidden_from_clients": user.hidden_from_clients,
        "blocked_until": user.blocked_until.isoformat() if user.blocked_until else None,
        "blocked_reason": user.blocked_reason,
        "blocked_by": user.blocked_by,
        "address": user.address,
        "latitude": user.latitude,
        "longitude": user.longitude,
        "stripe_customer_id": user.stripe_customer_id,
        "stripe_connect_account_id": user.stripe_connect_account_id,
        "payment_methods": user.payment_methods or [],
        "saved_addresses": user.saved_addresses or [],
        "email_verified": False,
        "phone_verified": False,
        "created_at": user.created_at.isoformat() if user.created_at else None,
    }

    return {
        "user": user_response,
        "session_token": session_token
    }

@api_router.post("/auth/login")
async def login(credentials: UserLogin):
    # Find user
    user_doc = await db.users.find_one(_ci_email(credentials.email), {"_id": 0})
    if not user_doc:
        raise HTTPException(status_code=401, detail="Invalid credentials")

    # Verify password
    if not user_doc.get("password_hash") or not verify_password(credentials.password, user_doc["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid credentials")

    user = User(**user_doc)

    # Reject blocked/banned users (auto-lift expired temporary blocks)
    if user.is_blocked:
        blocked_until = user.blocked_until
        if blocked_until:
            if isinstance(blocked_until, str):
                blocked_until = datetime.fromisoformat(blocked_until)
            if blocked_until.tzinfo is None:
                blocked_until = blocked_until.replace(tzinfo=timezone.utc)
            if blocked_until < datetime.now(timezone.utc):
                await db.users.update_one(
                    {"user_id": user.user_id},
                    {"$set": {"is_blocked": False, "blocked_until": None, "blocked_reason": None}}
                )
                user.is_blocked = False
            else:
                raise HTTPException(
                    status_code=403,
                    detail=f"Account blocked until {blocked_until.isoformat()}. Reason: {user.blocked_reason or 'Not specified'}"
                )
        else:
            raise HTTPException(
                status_code=403,
                detail=f"Account blocked. Reason: {user.blocked_reason or 'Not specified'}"
            )

    # Create session
    session_token = f"session_{uuid.uuid4().hex}"
    session_data = {
        "user_id": user.user_id,
        "session_token": session_token,
        "expires_at": datetime.now(timezone.utc) + timedelta(days=7),
        "created_at": datetime.now(timezone.utc)
    }
    await db.user_sessions.insert_one(session_data)

    return {
        "user": user.dict(),
        "session_token": session_token
    }

@api_router.get("/auth/google")
async def google_auth_redirect(request: Request):
    """Redirect to Emergent Google OAuth"""
    # REMINDER: DO NOT HARDCODE THE URL, OR ADD ANY FALLBACKS OR REDIRECT URLS, THIS BREAKS THE AUTH
    redirect_url = f"{str(request.base_url)}auth-callback"
    auth_url = f"https://auth.emergentagent.com/?redirect={redirect_url}"

    return {"auth_url": auth_url}

@api_router.post("/auth/verify-email")
async def verify_email(payload: Dict[str, Any] = Body(...)):
    """Verify a user's email with the 6-digit code sent at registration.
    Body: {"email": "...", "code": "123456"}"""
    email = (payload.get("email") or "").strip().lower()
    code = (payload.get("code") or "").strip()
    if not email or not code:
        raise HTTPException(status_code=422, detail="email + code required")
    rec = await db.email_verifications.find_one(_ci_email(email))
    if not rec:
        raise HTTPException(status_code=400, detail="No verification pending")
    if rec.get("attempts", 0) >= 5:
        raise HTTPException(status_code=429, detail="Too many attempts. Request a new code.")
    exp = rec.get("expires_at")
    if exp:
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if exp < datetime.now(timezone.utc):
            raise HTTPException(status_code=400, detail="Code expired")
    if rec.get("code") != code:
        await db.email_verifications.update_one({"_id": rec["_id"]}, {"$inc": {"attempts": 1}})
        raise HTTPException(status_code=400, detail="Invalid code")
    if rec.get("user_id"):
        await db.users.update_one({"user_id": rec["user_id"]}, {"$set": {"email_verified": True, "email_verified_at": datetime.now(timezone.utc)}})
    else:
        await db.users.update_one(_ci_email(email), {"$set": {"email_verified": True, "email_verified_at": datetime.now(timezone.utc)}})
    await db.email_verifications.delete_many(_ci_email(email))
    return {"ok": True, "verified": True}


@api_router.post("/auth/resend-verification")
async def resend_verification(payload: Dict[str, Any] = Body(...)):
    """Resend the verification code (rate-limited via 60s cooldown).
    Body: {"email": "..."}"""
    email = (payload.get("email") or "").strip().lower()
    if not email:
        raise HTTPException(status_code=422, detail="email required")
    user = await db.users.find_one(_ci_email(email), {"_id": 0, "user_id": 1, "email_verified": 1})
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if user.get("email_verified"):
        return {"ok": True, "already_verified": True}
    last = await db.email_verifications.find_one(_ci_email(email))
    if last and last.get("created_at"):
        created = last["created_at"]
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        if (datetime.now(timezone.utc) - created).total_seconds() < 60:
            raise HTTPException(status_code=429, detail="Please wait 60 seconds before requesting another code")
    import random as _r
    code = f"{_r.randint(0, 999999):06d}"
    await db.email_verifications.delete_many(_ci_email(email))
    await db.email_verifications.insert_one({
        "email": email, "user_id": user["user_id"], "code": code,
        "expires_at": datetime.now(timezone.utc) + timedelta(minutes=10),
        "created_at": datetime.now(timezone.utc), "attempts": 0,
    })
    sent = False
    try:
        sent = await _send_email(email, "Ono-Fix — New Verification Code", f"Your new verification code is: {code}\n\nExpires in 10 minutes.")
    except Exception:
        pass
    return {"ok": True, "email_sent": sent}


SMS_CONSENT_VERSION = "2026-06-v2"
SMS_CONSENT_TEXT = (
    "I agree to receive SMS verification codes from Ono-Fix to verify my phone "
    "number. Message frequency varies. Msg & data rates may apply. Reply STOP to "
    "opt out. Reply HELP for help."
)


@api_router.post("/auth/send-phone-code")
async def send_phone_code(request: Request, payload: Dict[str, Any] = Body(default={}), current_user: User = Depends(get_current_user)):
    """Send a 6-digit SMS code to verify the current user's phone.
    Optional body: {"phone": "+1...", "sms_consent": true, "consent_text": "...", "consent_version": "..."}.
    A signed opt-in proof (timestamp, IP, user-agent, consent text/version) is stored. 60s cooldown."""
    phone = (payload.get("phone") or current_user.phone or "").strip()
    if not phone:
        raise HTTPException(status_code=422, detail="Phone number required")
    # Carrier compliance: an explicit opt-in is required before we may text.
    if not payload.get("sms_consent"):
        raise HTTPException(status_code=422, detail="SMS consent is required to send a verification code")
    # If a new phone is provided, update the user record (and reset verified flag)
    if payload.get("phone") and payload["phone"].strip() != (current_user.phone or ""):
        await db.users.update_one({"user_id": current_user.user_id}, {"$set": {"phone": phone, "phone_verified": False}})

    # Store an immutable proof-of-consent record (kept for compliance/audit).
    fwd = request.headers.get("x-forwarded-for") or ""
    client_ip = (fwd.split(",")[0].strip() if fwd else None) or (request.client.host if request.client else None)
    now = datetime.now(timezone.utc)
    await db.sms_consents.insert_one({
        "user_id": current_user.user_id,
        "phone": phone,
        "consent": True,
        "consent_version": payload.get("consent_version") or SMS_CONSENT_VERSION,
        "consent_text": payload.get("consent_text") or SMS_CONSENT_TEXT,
        "ip_address": client_ip,
        "user_agent": request.headers.get("user-agent"),
        "source": "verify-phone",
        "created_at": now,
    })
    # Snapshot the latest opt-in on the user for quick lookups.
    await db.users.update_one(
        {"user_id": current_user.user_id},
        {"$set": {
            "sms_opt_in": True,
            "sms_opt_in_at": now,
            "sms_opt_in_ip": client_ip,
            "sms_consent_version": payload.get("consent_version") or SMS_CONSENT_VERSION,
        }},
    )

    # 60s cooldown
    last = await db.phone_verifications.find_one({"user_id": current_user.user_id})
    if last and last.get("created_at"):
        created = last["created_at"]
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        if (datetime.now(timezone.utc) - created).total_seconds() < 60:
            raise HTTPException(status_code=429, detail="Please wait 60 seconds before requesting another code")
    import random as _r
    code = f"{_r.randint(0, 999999):06d}"
    await db.phone_verifications.delete_many({"user_id": current_user.user_id})
    await db.phone_verifications.insert_one({
        "user_id": current_user.user_id, "phone": phone, "code": code,
        "expires_at": datetime.now(timezone.utc) + timedelta(minutes=10),
        "created_at": datetime.now(timezone.utc), "attempts": 0,
    })
    sent, sms_error = await _send_sms(phone, f"Ono-Fix: your verification code is {code}. It expires in 10 minutes.", verify_delivery=True)
    resp: Dict[str, Any] = {"ok": True, "sent": sent}
    if not sent and sms_error:
        resp["error"] = sms_error
    return resp


@api_router.post("/auth/verify-phone")
async def verify_phone(payload: Dict[str, Any] = Body(...), current_user: User = Depends(get_current_user)):
    """Verify the current user's phone with the 6-digit code. Body: {"code": "123456"}"""
    code = (payload.get("code") or "").strip()
    if not code:
        raise HTTPException(status_code=422, detail="code required")
    rec = await db.phone_verifications.find_one({"user_id": current_user.user_id})
    if not rec:
        raise HTTPException(status_code=400, detail="No verification pending")
    if rec.get("attempts", 0) >= 5:
        raise HTTPException(status_code=429, detail="Too many attempts. Request a new code.")
    exp = rec.get("expires_at")
    if exp:
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if exp < datetime.now(timezone.utc):
            raise HTTPException(status_code=400, detail="Code expired")
    if rec.get("code") != code:
        await db.phone_verifications.update_one({"_id": rec["_id"]}, {"$inc": {"attempts": 1}})
        raise HTTPException(status_code=400, detail="Invalid code")
    await db.users.update_one(
        {"user_id": current_user.user_id},
        {"$set": {"phone_verified": True, "phone_verified_at": datetime.now(timezone.utc), "phone": rec.get("phone")}}
    )
    await db.phone_verifications.delete_many({"user_id": current_user.user_id})
    return {"ok": True, "verified": True}


@api_router.post("/auth/session")
async def create_session_from_oauth(session_id: str = Header(..., alias="X-Session-ID"), request: Request = None):
    """Exchange OAuth session_id for user session.
    REMINDER: DO NOT HARDCODE THE URL, OR ADD ANY FALLBACKS OR REDIRECT URLS, THIS BREAKS THE AUTH
    """
    async with httpx.AsyncClient() as client:
        response = await client.get(
            "https://demobackend.emergentagent.com/auth/v1/env/oauth/session-data",
            headers={"X-Session-ID": session_id}
        )

        if response.status_code != 200:
            raise HTTPException(status_code=401, detail="Invalid session ID")

        oauth_data = response.json()

    # Check if user exists
    user_doc = await db.users.find_one({"email": oauth_data["email"]}, {"_id": 0})

    if user_doc:
        # Update existing user (Google login)
        await db.users.update_one(
            {"user_id": user_doc["user_id"]},
            {"$set": {
                "name": oauth_data["name"],
                "picture": oauth_data["picture"],
                "google_id": oauth_data["id"]
            }}
        )
        user = User(**user_doc)
        is_new_user = False
    else:
        # New user — implicit acceptance of Terms on first Google sign-in (the
        # button on the frontend states the user agrees to Terms & Privacy)
        user_id = f"user_{uuid.uuid4().hex[:12]}"
        user = User(
            user_id=user_id,
            email=oauth_data["email"],
            name=oauth_data["name"],
            picture=oauth_data["picture"],
            google_id=oauth_data["id"],
            role=UserRole.CLIENT
        )
        user_dict = user.dict()
        user_dict["accepted_terms_at"] = datetime.now(timezone.utc)
        user_dict["accepted_terms_version"] = TERMS_VERSION
        user_dict["accepted_terms_via"] = "google_oauth"
        user_dict["accepted_terms_ip"] = _client_ip(request)
        user_dict["accepted_terms_user_agent"] = (request.headers.get("user-agent") if request else None)
        await db.users.insert_one(user_dict)
        await _record_terms_acceptance(user.user_id, oauth_data["email"], str(user.role), request, "google")
        is_new_user = True
        asyncio.create_task(_send_welcome_email(user_dict))

    # Create session
    session_token = oauth_data["session_token"]
    session_data = {
        "user_id": user.user_id,
        "session_token": session_token,
        "expires_at": datetime.now(timezone.utc) + timedelta(days=7),
        "created_at": datetime.now(timezone.utc)
    }
    await db.user_sessions.insert_one(session_data)

    return {
        "user": user.dict(),
        "session_token": session_token,
        "is_new_user": is_new_user
    }

@api_router.get("/auth/me")
async def get_me(current_user: User = Depends(get_current_user)):
    return current_user.dict()

@api_router.post("/auth/logout")
async def logout(authorization: Optional[str] = Header(None), request: Request = None):
    session_token = None

    if request:
        session_token = request.cookies.get("session_token")

    if not session_token and authorization:
        if authorization.startswith("Bearer "):
            session_token = authorization.replace("Bearer ", "")

    if session_token:
        await db.user_sessions.delete_one({"session_token": session_token})

    return {"message": "Logged out successfully"}

# Service Routes
@api_router.get("/services")
async def get_services(category: Optional[ServiceCategory] = None, available: Optional[bool] = None):
    query = {}
    if category:
        query["category"] = category
    if available is not None:
        query["available"] = available

    services = await db.services.find(query, {"_id": 0}).to_list(100)
    return services

@api_router.get("/services/{service_id}")
async def get_service(service_id: str):
    service = await db.services.find_one({"service_id": service_id}, {"_id": 0})
    if not service:
        raise HTTPException(status_code=404, detail="Service not found")
    return service

@api_router.post("/services")
async def create_service(service_data: ServiceCreate, current_user: User = Depends(require_admin)):
    service_id = f"service_{uuid.uuid4().hex[:12]}"
    service = Service(
        service_id=service_id,
        **service_data.dict()
    )

    await db.services.insert_one(service.dict())
    return service.dict()

@api_router.put("/services/{service_id}")
async def update_service(service_id: str, service_data: ServiceCreate, current_user: User = Depends(require_admin)):
    result = await db.services.update_one(
        {"service_id": service_id},
        {"$set": service_data.dict(exclude_unset=True)}
    )

    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Service not found")

    updated_service = await db.services.find_one({"service_id": service_id}, {"_id": 0})
    return updated_service

@api_router.delete("/services/{service_id}")
async def delete_service(service_id: str, current_user: User = Depends(require_admin)):
    result = await db.services.delete_one({"service_id": service_id})

    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Service not found")

    return {"message": "Service deleted successfully"}

# Booking Routes
DEFAULT_SERVICE_AREA = {
    "enabled": True,
    "states": [],
    "cities": ["Chicago"],
    "centers": [{"label": "Chicago", "lat": 41.8781, "lng": -87.6298, "radius_miles": 30}],
    "message": "Ono-Fix isn't available in your area just yet — but we're expanding fast and will be there soon!",
}


async def _get_service_area() -> dict:
    doc = await db.settings.find_one({"setting_id": "service_area"}, {"_id": 0})
    if not doc:
        return dict(DEFAULT_SERVICE_AREA)
    sa = dict(DEFAULT_SERVICE_AREA)
    sa.update({k: v for k, v in doc.items() if k != "setting_id"})
    return sa


def _haversine_miles(lat1, lng1, lat2, lng2) -> float:
    import math
    r = 3958.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlam / 2) ** 2
    return r * 2 * math.asin(math.sqrt(a))


def _is_location_allowed(sa: dict, state=None, city=None, lat=None, lng=None) -> bool:
    if not sa or not sa.get("enabled"):
        return True
    states = [s.strip().lower() for s in (sa.get("states") or []) if s]
    cities = [c.strip().lower() for c in (sa.get("cities") or []) if c]
    centers = sa.get("centers") or []
    if not states and not cities and not centers:
        return True
    if state and states and str(state).strip().lower() in states:
        return True
    if city and cities and str(city).strip().lower() in cities:
        return True
    if lat is not None and lng is not None and centers:
        try:
            for c in centers:
                if _haversine_miles(float(lat), float(lng), float(c["lat"]), float(c["lng"])) <= float(c.get("radius_miles", 30)):
                    return True
        except (TypeError, ValueError, KeyError):
            pass
    return False



_geocode_cache: Dict[str, tuple] = {}

async def _geocode_place(query: Optional[str]):
    """Server-side geocode a place/city string to (lat, lng).

    Runs server-to-server (no browser CORS/rate-limit issues that make the
    client-side Nominatim call fail). Cached in-memory. Returns (None, None)
    on failure so callers can fall back gracefully.
    """
    if not query or not str(query).strip():
        return None, None
    key = str(query).strip().lower()
    if key in _geocode_cache:
        return _geocode_cache[key]
    result = (None, None)
    try:
        # Open-Meteo geocoding matches by place name; use the part before a comma.
        name = str(query).split(",")[0].strip()
        async with httpx.AsyncClient(timeout=6.0) as client:
            r = await client.get(
                "https://geocoding-api.open-meteo.com/v1/search",
                params={"name": name, "count": 1, "language": "en", "country": "US"},
                headers={"User-Agent": "Ono-Fix/1.0"},
            )
            if r.status_code == 200:
                res = (r.json() or {}).get("results") or []
                if res:
                    result = (float(res[0]["latitude"]), float(res[0]["longitude"]))
    except Exception:
        result = (None, None)
    _geocode_cache[key] = result
    return result


def _provider_service_match(executor: dict, city, lat, lng):
    """Return (has_config, covers) for a provider vs a client location.

    has_config=False  → the provider hasn't declared any service area at all
                        (hidden from every client).
    covers            → whether the provider's area covers the given location.
                        When no client location is supplied, covers defaults to
                        True (nothing to match against). Radius is in miles.
    """
    profile = executor.get("profile") or {}
    executor_cities = [c.lower() for c in (profile.get("service_cities") or [])]
    executor_zones  = [z.lower() for z in (profile.get("service_zones") or [])]
    # Work zone comes from the PROFILE only (service area set on the map).
    # The provider's residential city/coords (user-level) is NOT a work-zone
    # declaration and must not be used for coverage.
    exec_lat  = profile.get("latitude")
    exec_lng  = profile.get("longitude")
    exec_radius = profile.get("service_radius_km") or 0
    has_geo = bool(exec_lat and exec_lng and exec_radius and exec_radius > 0)
    has_config = bool(executor_cities or executor_zones or has_geo)
    if not has_config:
        return False, False
    if not city and (lat is None or lng is None):
        return True, True
    covers = False
    if city:
        cl = str(city).lower().strip()
        for ec in executor_cities + executor_zones:
            if cl == ec or cl in ec or ec in cl:
                covers = True
                break
    if not covers and has_geo and lat is not None and lng is not None:
        try:
            if _haversine_miles(float(lat), float(lng), float(exec_lat), float(exec_lng)) <= float(exec_radius):
                covers = True
        except (TypeError, ValueError):
            pass
    return True, covers


_WAITLIST_TRIGGER_FIELDS = {
    "skills", "service_zones", "service_radius_km",
    "service_cities", "latitude", "longitude",
}


async def _notify_waitlist_matches(user_id: str):
    """When a provider updates their skills or service area, notify any
    waitlisted clients whose category + location are now covered.

    Email only (per product decision). Idempotent: each waitlist entry is
    marked with `notified_at` so a client is never emailed twice."""
    try:
        profile = await db.executor_profiles.find_one({"user_id": user_id}, {"_id": 0})
        if not profile:
            return
        skills = profile.get("skills") or []
        if not skills:
            return
        entries = await db.waitlist.find({
            "notified_at": {"$exists": False},
            "email": {"$nin": [None, ""]},
        }).to_list(2000)
        if not entries:
            return
        for entry in entries:
            category = entry.get("category") or ""
            # 1. Category / skill match
            if category and not any(_skill_matches_category(s, category) for s in skills):
                continue
            # 2. Location coverage (radius in miles / city match)
            _has_cfg, covers = _provider_service_match(
                {"profile": profile},
                entry.get("city"),
                entry.get("latitude"),
                entry.get("longitude"),
            )
            if not covers:
                continue
            # 3. Notify via email
            cat_name = entry.get("category_name") or category or "your request"
            name = entry.get("name") or "there"
            subject = f'Good news — a pro for "{cat_name}" is now available on Ono-Fix'
            body = (
                f"Hi {name},\n\n"
                f'You asked us to notify you when a professional for "{cat_name}" '
                f"becomes available in your area. Great news — a pro just joined and "
                f"can now help you!\n\n"
                f"Open the app to book your service now.\n\n"
                f"— The Ono-Fix Team"
            )
            ok = await _send_email(entry["email"], subject, body)
            await db.waitlist.update_one(
                {"waitlist_id": entry.get("waitlist_id")},
                {"$set": {
                    "notified_at": datetime.now(timezone.utc).isoformat(),
                    "matched_provider_id": user_id,
                    "notify_email_sent": bool(ok),
                }},
            )
    except Exception as e:
        logger.warning("Waitlist match notification failed for %s: %s", user_id, e)




@api_router.post("/bookings")
async def create_booking(booking_data: BookingCreate, current_user: User = Depends(get_current_user)):
    await _assert_not_payment_blocked(current_user)
    if booking_data.provider_id:
        _pv = await db.users.find_one({"user_id": booking_data.provider_id}, {"_id": 0, "search_paused": 1})
        if _pv and _pv.get("search_paused"):
            raise HTTPException(status_code=409, detail="This pro is not active right now and can't be booked.")
    # Service-area gate: block bookings outside the configured working zone.
    sa = await _get_service_area()
    if not _is_location_allowed(sa, booking_data.state, booking_data.city, booking_data.latitude, booking_data.longitude):
        raise HTTPException(status_code=451, detail={
            "code": "OUTSIDE_SERVICE_AREA",
            "message": sa.get("message") or DEFAULT_SERVICE_AREA["message"],
        })
    # Get service details
    service = None
    if booking_data.service_id:
        service = await db.services.find_one({"service_id": booking_data.service_id}, {"_id": 0})

    booking_id = f"booking_{uuid.uuid4().hex[:12]}"

    # Calculate price
    price = 0
    if service:
        price = service.get("base_price", 0) or service.get("price", 0)
    if booking_data.estimated_hours:
        price = price * booking_data.estimated_hours

    booking = Booking(
        booking_id=booking_id,
        client_id=current_user.user_id,
        service_id=booking_data.service_id,
        category=booking_data.category,
        title=booking_data.title,
        description=booking_data.description,
        date=booking_data.date,
        time=booking_data.time,
        address=booking_data.address,
        latitude=booking_data.latitude,
        longitude=booking_data.longitude,
        notes=booking_data.notes,
        problem_description=booking_data.problem_description,
        problem_photos=booking_data.problem_photos,
        estimated_hours=booking_data.estimated_hours,
        allow_offers=booking_data.allow_offers,
        total_price=price,
        # If client picked a specific provider, the booking starts in
        # pending_acceptance — provider must Accept before the client
        # sees it as "Accepted". Without a provider it remains POSTED.
        status=(BookingStatus.PENDING_ACCEPTANCE if booking_data.provider_id else BookingStatus.POSTED)
    )

    booking_dict = booking.dict()
    # Save extra fields not in Booking model
    booking_dict['city'] = booking_data.city
    booking_dict['state'] = booking_data.state
    booking_dict['unit'] = booking_data.unit
    booking_dict['zip'] = booking_data.zip
    booking_dict['provider_id'] = booking_data.provider_id
    booking_dict['provider_hourly_rate'] = booking_data.provider_hourly_rate
    booking_dict['urgency'] = booking_data.urgency
    booking_dict['problem_type'] = booking_data.problem_type
    booking_dict['tools_needed'] = booking_data.tools_needed
    booking_dict['flexible_date'] = booking_data.flexible_date
    booking_dict['preferred_time_range'] = booking_data.preferred_time_range
    booking_dict['promo_code'] = booking_data.promo_code
    if booking_data.total_price:
        booking_dict['total_price'] = booking_data.total_price

    await db.bookings.insert_one(booking_dict)

    # If client pre-selected a provider — apply commission, create task in
    # pending_acceptance, and notify
    if booking_data.provider_id:
        # Apply per-category commission so the booking's total_price equals
        # the marked-up client_total (executor_rate / (1 - commission/100))
        executor_rate = float(booking_data.provider_hourly_rate or price or 0)
        pricing = await compute_client_pricing(executor_rate, booking_data.category)
        client_total = pricing["client_total"]

        # Persist the snapshot on the booking
        await db.bookings.update_one(
            {"booking_id": booking_id},
            {"$set": {
                "total_price": client_total,
                "executor_rate": pricing["executor_rate"],
                "commission_rate_snapshot": pricing["commission_rate"],
                "commission_amount": pricing["commission_amount"],
                "platform_take": pricing["platform_take"],
                "executor_take": pricing["executor_take"],
            }}
        )
        booking_dict["total_price"] = client_total
        booking_dict["executor_take"] = pricing["executor_take"]
        booking_dict["platform_take"] = pricing["platform_take"]
        booking_dict["commission_rate_snapshot"] = pricing["commission_rate"]

        task_id = f"task_{uuid.uuid4().hex[:12]}"
        task_doc = {
            "task_id": task_id,
            "booking_id": booking_id,
            "client_id": current_user.user_id,
            "provider_id": booking_data.provider_id,
            "title": booking_data.title,
            "description": booking_data.description,
            "address": booking_data.address,
            "city": booking_data.city,
            "state": booking_data.state,
            "unit": booking_data.unit,
            "zip": booking_data.zip,
            "latitude": booking_data.latitude,
            "longitude": booking_data.longitude,
            "date": booking_data.date,
            "time": booking_data.time,
            # PENDING_ACCEPTANCE so the provider must explicitly Accept
            "status": "pending_acceptance",
            "provider_hourly_rate": booking_data.provider_hourly_rate,
            "total_price": client_total,
            "executor_take": pricing["executor_take"],
            "platform_take": pricing["platform_take"],
            "commission_rate_snapshot": pricing["commission_rate"],
            "photos": booking_data.problem_photos or [],
            "scheduled_date": booking_data.date,
            "scheduled_time": booking_data.time,
            "created_at": datetime.now(timezone.utc),
        }
        await db.tasks.insert_one(task_doc)

        # Notify the chosen provider that they have a pending task to accept
        await notify_user(
            booking_data.provider_id,
            "new_task_pending",
            "A new order is awaiting confirmation",
            f"You have a new order \"{booking_data.title}\" — please accept or decline it.",
            related_id=task_id,
            related_type="task",
        )

    booking_dict.pop("_id", None)

    # Telegram alert to admins — a new order was created on the platform.
    try:
        _cat = booking_data.category or booking_data.title or "New order"
        _addr = ", ".join([p for p in [booking_data.address, booking_data.city, booking_data.state] if p])
        _price = booking_dict.get("total_price") or price or 0
        _msg = (
            f"🆕 <b>New order</b>\n"
            f"Service: {_cat}\n"
            f"Client: {current_user.name}\n"
            f"When: {booking_data.date} {booking_data.time}\n"
            f"Where: {_addr}\n"
            f"Total: ${float(_price):.0f}"
        )
        asyncio.create_task(_notify_admins_telegram(_msg))
    except Exception as e:
        logger.warning("Telegram new-order alert failed: %s", e)

    # Email alert to admins/moderators about the new order.
    try:
        _admins = await db.users.find(
            {"role": {"$in": ["admin", "moderator"]}, "email": {"$nin": [None, ""]}},
            {"_id": 0, "email": 1},
        ).to_list(50)
        _cat2 = booking_data.category or booking_data.title or "New order"
        _addr2 = ", ".join([p for p in [booking_data.address, booking_data.city, booking_data.state] if p])
        _price2 = booking_dict.get("total_price") or price or 0
        _subject = f"New order: {_cat2}"
        _body = (
            f"A new order was created on Ono-Fix.\n\n"
            f"Service: {_cat2}\n"
            f"Client: {current_user.name}\n"
            f"When: {booking_data.date} {booking_data.time}\n"
            f"Where: {_addr2}\n"
            f"Total: ${float(_price2):.0f}\n"
        )
        for _a in _admins:
            asyncio.create_task(_send_email_now(_a["email"], _subject, _body))
    except Exception as e:
        logger.warning("Email new-order alert failed: %s", e)

    return JSONResponse(content=clean_bson(booking_dict))

@api_router.get("/bookings")
async def get_bookings(current_user: User = Depends(get_current_user)):
    query = {}
    if current_user.role == UserRole.CLIENT:
        query["client_id"] = current_user.user_id
    elif current_user.role == UserRole.PROVIDER:
        query["provider_id"] = current_user.user_id
    # Admin sees all bookings

    # Exclude heavy base64 fields from list view to keep response small & fast
    # (problem_photos alone can be ~3.5 MB per booking)
    _booking_list_projection = {"_id": 0, "problem_photos": 0}
    bookings = await db.bookings.find(query, _booking_list_projection).sort("created_at", -1).to_list(100)

    if not bookings:
        return JSONResponse(content=[])

    # Batch-fetch related data to avoid N+1 queries
    # Collect all unique IDs
    service_ids = list({b["service_id"] for b in bookings if b.get("service_id")})
    user_ids = list({b["client_id"] for b in bookings} | {b["provider_id"] for b in bookings if b.get("provider_id")})
    booking_ids = [b["booking_id"] for b in bookings]

    # Batch queries (3 queries instead of N*4)
    _user_list_projection = {"_id": 0, "password_hash": 0, "picture": 0}
    services_list = await db.services.find({"service_id": {"$in": service_ids}}, {"_id": 0}).to_list(len(service_ids)) if service_ids else []
    users_list = await db.users.find({"user_id": {"$in": user_ids}}, _user_list_projection).to_list(len(user_ids))
    tasks_list = await db.tasks.find(
        {"booking_id": {"$in": booking_ids}},
        {"_id": 0, "task_id": 1, "status": 1, "title": 1, "provider_id": 1, "booking_id": 1}
    ).to_list(len(booking_ids))

    # Build lookup maps
    services_map = {s["service_id"]: s for s in services_list}
    users_map = {u["user_id"]: u for u in users_list}
    tasks_map = {t["booking_id"]: t for t in tasks_list}

    # Enrich bookings from maps (no more DB calls)
    for booking in bookings:
        booking["service"] = services_map.get(booking.get("service_id"))
        booking["client"] = users_map.get(booking.get("client_id"))
        booking["provider"] = users_map.get(booking.get("provider_id"))
        booking["task"] = tasks_map.get(booking["booking_id"])

    return JSONResponse(content=clean_bson(bookings))

@api_router.get("/bookings/{booking_id}")
async def get_booking(booking_id: str, current_user: User = Depends(get_current_user)):
    booking = await db.bookings.find_one({"booking_id": booking_id}, {"_id": 0})
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")

    # Check access
    if current_user.role != UserRole.ADMIN:
        if current_user.role == UserRole.CLIENT and booking["client_id"] != current_user.user_id:
            raise HTTPException(status_code=403, detail="Access denied")
        if current_user.role == UserRole.PROVIDER and booking.get("provider_id") != current_user.user_id:
            raise HTTPException(status_code=403, detail="Access denied")

    # Enrich with all related data
    if booking.get("service_id"):
        service = await db.services.find_one({"service_id": booking["service_id"]}, {"_id": 0})
        booking["service"] = service
    else:
        booking["service"] = None
    client = await db.users.find_one({"user_id": booking["client_id"]}, {"_id": 0, "password_hash": 0})
    booking["client"] = client
    if booking.get("provider_id"):
        provider = await db.users.find_one({"user_id": booking["provider_id"]}, {"_id": 0, "password_hash": 0})
        booking["provider"] = provider
        # Get provider profile for ratings
        profile = await db.executor_profiles.find_one({"user_id": booking["provider_id"]}, {"_id": 0})
        booking["provider_profile"] = profile
    # Get reviews for this booking
    reviews = await db.reviews.find({"booking_id": booking_id}, {"_id": 0}).to_list(10)
    booking["reviews"] = reviews
    # Get linked task
    task = await db.tasks.find_one({"booking_id": booking_id}, {"_id": 0})
    booking["task"] = task

    return JSONResponse(content=clean_bson(booking))

@api_router.put("/bookings/{booking_id}")
async def update_booking(booking_id: str, status: BookingStatus, provider_id: Optional[str] = None, current_user: User = Depends(get_current_user)):
    booking = await db.bookings.find_one({"booking_id": booking_id}, {"_id": 0})
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")

    update_data = {"status": status}
    if provider_id and current_user.role == UserRole.ADMIN:
        update_data["provider_id"] = provider_id

    await db.bookings.update_one(
        {"booking_id": booking_id},
        {"$set": update_data}
    )

    # Send notification if provider assigned
    if provider_id:
        provider = await db.users.find_one({"user_id": provider_id}, {"_id": 0})
        if provider and provider.get("telegram_chat_id") and _pref_on(provider, "telegram"):
            service = await db.services.find_one({"service_id": booking["service_id"]}, {"_id": 0})
            message = f"🔔 *New order!*\n\nService: {service['name']}\nDate: {booking['date']} at {booking['time']}\nAddress: {booking['address']}"
            await send_telegram_notification(provider["telegram_chat_id"], message)

    updated_booking = await db.bookings.find_one({"booking_id": booking_id}, {"_id": 0})
    return updated_booking

class BookingAssign(BaseModel):
    provider_id: str
    due_date: Optional[str] = None
    due_time: Optional[str] = None
    custom_price: Optional[float] = None
    notes: Optional[str] = None

@api_router.post("/admin/bookings/{booking_id}/assign")
async def admin_assign_booking(
    booking_id: str,
    assign_data: BookingAssign,
    current_user: User = Depends(require_admin)
):
    """Admin assigns booking to executor and creates a task"""
    booking = await db.bookings.find_one({"booking_id": booking_id}, {"_id": 0})
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")

    # Get service info
    service = await db.services.find_one({"service_id": booking["service_id"]}, {"_id": 0})

    # Create task for executor
    task_id = f"task_{uuid.uuid4().hex[:12]}"
    task = Task(
        task_id=task_id,
        booking_id=booking_id,
        client_id=booking["client_id"],
        provider_id=assign_data.provider_id,
        title=f"Order: {service['name'] if service else 'Service'}",
        description=booking.get("problem_description") or booking.get("notes") or service.get("description", ""),
        status=TaskStatus.ASSIGNED,
        assigned_by=current_user.user_id,
        due_date=assign_data.due_date or booking["date"],
        due_time=assign_data.due_time or booking["time"],
        address=booking["address"],
        custom_price=assign_data.custom_price or booking["total_price"],
        notes=assign_data.notes
    )

    await db.tasks.insert_one(task.dict())

    # Update booking
    await db.bookings.update_one(
        {"booking_id": booking_id},
        {"$set": {
            "status": BookingStatus.ASSIGNED,
            "provider_id": assign_data.provider_id
        }}
    )

    # Send notification to executor
    provider = await db.users.find_one({"user_id": assign_data.provider_id}, {"_id": 0})
    if provider and provider.get("telegram_chat_id") and _pref_on(provider, "telegram"):
        message = f"📋 *New task!*\n\nService: {service['name'] if service else 'Service'}\nDate: {booking['date']} at {booking['time']}\nAddress: {booking['address']}\nPrice: ${assign_data.custom_price or booking['total_price']}"
        await send_telegram_notification(provider["telegram_chat_id"], message)

    return {"message": "Booking assigned", "task_id": task_id, "booking_status": BookingStatus.ASSIGNED}

class BookingUpdate(BaseModel):
    date: Optional[str] = None
    time: Optional[str] = None
    total_price: Optional[float] = None
    address: Optional[str] = None
    notes: Optional[str] = None
    status: Optional[BookingStatus] = None

@api_router.put("/admin/bookings/{booking_id}")
async def admin_update_booking(
    booking_id: str,
    update_data: BookingUpdate,
    current_user: User = Depends(require_admin)
):
    """Admin updates booking details"""
    booking = await db.bookings.find_one({"booking_id": booking_id}, {"_id": 0})
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")

    updates = update_data.dict(exclude_unset=True)
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")

    await db.bookings.update_one(
        {"booking_id": booking_id},
        {"$set": updates}
    )

    # Update linked task if exists
    if booking.get("provider_id"):
        task_updates = {}
        if update_data.date:
            task_updates["due_date"] = update_data.date
        if update_data.time:
            task_updates["due_time"] = update_data.time
        if update_data.total_price:
            task_updates["custom_price"] = update_data.total_price
        if update_data.address:
            task_updates["address"] = update_data.address

        if task_updates:
            await db.tasks.update_one(
                {"booking_id": booking_id},
                {"$set": task_updates}
            )

    updated_booking = await db.bookings.find_one({"booking_id": booking_id}, {"_id": 0})
    return updated_booking

# Task Routes
@api_router.post("/tasks")
async def create_task(task_data: TaskCreate, current_user: User = Depends(require_admin)):
    task_id = f"task_{uuid.uuid4().hex[:12]}"
    task = Task(
        task_id=task_id,
        **task_data.dict(),
        status=TaskStatus.ASSIGNED,
        assigned_by=current_user.user_id
    )

    await db.tasks.insert_one(task.dict())

    # Update booking status if linked
    if task_data.booking_id:
        await db.bookings.update_one(
            {"booking_id": task_data.booking_id},
            {"$set": {"status": BookingStatus.ASSIGNED, "provider_id": task_data.provider_id}}
        )

    # Send Telegram notification
    provider = await db.users.find_one({"user_id": task_data.provider_id}, {"_id": 0})
    if provider and provider.get("telegram_chat_id") and _pref_on(provider, "telegram"):
        message = f"📋 *New task!*\n\nTitle: {task_data.title}\nDescription: {task_data.description}\nDate: {task_data.due_date or 'Not specified'}"
        await send_telegram_notification(provider["telegram_chat_id"], message)

    return task.dict()

@api_router.get("/tasks")
async def get_tasks(current_user: User = Depends(get_current_user)):
    query = {}
    if current_user.role == UserRole.PROVIDER:
        query["provider_id"] = current_user.user_id
    elif current_user.role == UserRole.CLIENT:
        query["client_id"] = current_user.user_id
    # Admin sees all tasks

    tasks = await db.tasks.find(query, {"_id": 0}).sort("created_at", -1).to_list(100)

    # Enrich with provider/client info
    for task in tasks:
        if task.get("provider_id"):
            provider = await db.users.find_one({"user_id": task["provider_id"]}, {"_id": 0, "password_hash": 0})
            task["provider"] = provider
        if task.get("client_id"):
            client = await db.users.find_one({"user_id": task["client_id"]}, {"_id": 0, "password_hash": 0})
            task["client"] = client

    return tasks

@api_router.get("/tasks/{task_id}")
async def get_task(task_id: str, current_user: User = Depends(get_current_user)):
    task = await db.tasks.find_one({"task_id": task_id}, {"_id": 0})

    # Fallback 1: task was created from a booking — look up by booking_id in tasks
    if not task:
        task = await db.tasks.find_one({"booking_id": task_id}, {"_id": 0})

    # Fallback 2: look up in bookings collection (task_id may be a booking_id, not yet accepted)
    if not task:
        booking = await db.bookings.find_one({"booking_id": task_id}, {"_id": 0})
        if booking:
            task = dict(booking)
            task["task_id"] = booking["booking_id"]
            task["scheduled_date"] = booking.get("date", "")
            task["scheduled_time"] = booking.get("time", "")
            task["estimated_price"] = booking.get("total_price") or booking.get("estimated_price")
            task["photos"] = booking.get("problem_photos") or []
            task["allow_offers"] = booking.get("allow_offers", True)
            task["source"] = "booking"
        else:
            raise HTTPException(status_code=404, detail="Task not found")

    # Check access — for open bookings (no provider yet), any provider can view
    provider_id = task.get("provider_id")
    if current_user.role == UserRole.PROVIDER and provider_id and provider_id != current_user.user_id:
        raise HTTPException(status_code=403, detail="Access denied")
    if current_user.role == UserRole.CLIENT and task.get("client_id") != current_user.user_id:
        raise HTTPException(status_code=403, detail="Access denied")

    # Enrich with related info
    if task.get("client_id"):
        client_doc = await db.users.find_one({"user_id": task["client_id"]}, {"_id": 0, "password_hash": 0})
        task["client"] = client_doc
    if task.get("provider_id"):
        provider = await db.users.find_one({"user_id": task["provider_id"]}, {"_id": 0, "password_hash": 0})
        task["provider"] = provider
    if task.get("booking_id") and task.get("source") != "booking":
        booking = await db.bookings.find_one({"booking_id": task["booking_id"]}, {"_id": 0})
        task["booking"] = booking
        # Enrich photos from booking if task doesn't have them
        if booking:
            booking_photos = booking.get("problem_photos") or booking.get("photos") or []
            task_photos = task.get("photos") or []
            # Merge photos, avoiding duplicates
            all_photos = list(dict.fromkeys(task_photos + booking_photos))
            task["photos"] = all_photos
            task["problem_photos"] = all_photos
            # Also enrich description if missing
            if not task.get("description") and booking.get("problem_description"):
                task["description"] = booking["problem_description"]
            if not task.get("address") and booking.get("address"):
                task["address"] = booking["address"]

    return task

@api_router.put("/tasks/{task_id}")
async def update_task(
    task_id: str,
    task_update: TaskUpdate,
    current_user: User = Depends(get_current_user)
):
    """Update task - Provider can update status and comments, Admin can update everything"""
    task = await db.tasks.find_one({"task_id": task_id}, {"_id": 0})
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    # Check access
    if current_user.role == UserRole.PROVIDER and task["provider_id"] != current_user.user_id:
        raise HTTPException(status_code=403, detail="Access denied")

    update_data = task_update.dict(exclude_unset=True)

    # Track status changes for timestamps
    if task_update.status == TaskStatus.ACCEPTED and task["status"] == TaskStatus.ASSIGNED:
        update_data["started_at"] = None  # Will be set when IN_PROGRESS
        # Update booking status
        if task.get("booking_id"):
            await db.bookings.update_one(
                {"booking_id": task["booking_id"]},
                {"$set": {"status": BookingStatus.ACCEPTED}}
            )

    if task_update.status == TaskStatus.IN_PROGRESS:
        update_data["started_at"] = datetime.now(timezone.utc)
        if task.get("booking_id"):
            await db.bookings.update_one(
                {"booking_id": task["booking_id"]},
                {"$set": {"status": BookingStatus.IN_PROGRESS}}
            )

    if task_update.status == TaskStatus.COMPLETED:
        update_data["completed_at"] = datetime.now(timezone.utc)
        if task.get("booking_id"):
            await db.bookings.update_one(
                {"booking_id": task["booking_id"]},
                {"$set": {"status": BookingStatus.COMPLETED}}
            )

    if update_data:
        await db.tasks.update_one(
            {"task_id": task_id},
            {"$set": update_data}
        )

    updated_task = await db.tasks.find_one({"task_id": task_id}, {"_id": 0})
    return updated_task

@api_router.post("/tasks/{task_id}/accept")
async def accept_task(task_id: str, current_user: User = Depends(get_current_user)):
    """Executor accepts the task — works for both tasks collection and bookings collection"""
    if current_user.role != UserRole.PROVIDER:
        raise HTTPException(status_code=403, detail="Only providers can accept tasks")

    # Mandatory Stripe Identity verification before a provider can accept work (when enabled)
    _s = await get_settings()
    if getattr(_s, "require_identity_verification", False):
        _pv = await db.users.find_one({"user_id": current_user.user_id}, {"_id": 0, "identity_verified": 1})
        if not (_pv or {}).get("identity_verified"):
            raise HTTPException(status_code=403, detail="Please complete identity verification (Stripe Identity) before accepting jobs.")

    # Try tasks collection first
    task = await db.tasks.find_one({"task_id": task_id}, {"_id": 0})

    if task:
        # Classic task flow
        if task.get("provider_id") and task["provider_id"] != current_user.user_id:
            raise HTTPException(status_code=403, detail="This task is not assigned to you")
        if task["status"] not in [TaskStatus.ASSIGNED, TaskStatus.POSTED, TaskStatus.OFFERING, TaskStatus.PENDING_ACCEPTANCE]:
            raise HTTPException(status_code=400, detail="Task cannot be accepted in current status")
        now = datetime.now(timezone.utc)
        await db.tasks.update_one(
            {"task_id": task_id},
            {"$set": {
                "status": TaskStatus.ASSIGNED,
                "provider_id": current_user.user_id,
                "accepted_at": now,
                "updated_at": now
            }}
        )
        if task.get("booking_id"):
            await db.bookings.update_one(
                {"booking_id": task["booking_id"]},
                {"$set": {"status": BookingStatus.ASSIGNED, "provider_id": current_user.user_id, "accepted_at": now}}
            )
        # Notify the client that the executor accepted
        client_id = task.get("client_id") or task.get("user_id")
        if client_id:
            await notify_user(
                client_id,
                "booking_accepted",
                "The pro accepted the order",
                f"The pro confirmed the task \"{task.get('title') or task.get('description') or 'Order'}\". Expect it to be done soon.",
                related_id=task.get("booking_id") or task_id,
                related_type="booking",
            )
        return {"message": "Task accepted", "status": TaskStatus.ASSIGNED}

    # Fallback: try bookings collection
    booking = await db.bookings.find_one({"booking_id": task_id}, {"_id": 0})
    if not booking:
        raise HTTPException(status_code=404, detail="Task not found")

    if booking.get("provider_id") and booking["provider_id"] != current_user.user_id:
        raise HTTPException(status_code=403, detail="This booking is already taken")

    if booking["status"] not in ["posted", "offering"]:
        raise HTTPException(status_code=400, detail="Booking cannot be accepted in current status")

    # Assign provider to booking
    now = datetime.now(timezone.utc)
    await db.bookings.update_one(
        {"booking_id": task_id},
        {"$set": {
            "status": BookingStatus.ASSIGNED,
            "provider_id": current_user.user_id,
            "accepted_at": now,
            "updated_at": now
        }}
    )

    # Create a task entry so subsequent status changes work
    new_task_id = f"task_{task_id[8:]}" if task_id.startswith("booking_") else f"task_{task_id}"
    task_doc = {
        "task_id": new_task_id,
        "booking_id": task_id,
        "client_id": booking.get("client_id"),
        "provider_id": current_user.user_id,
        "title": booking.get("title", ""),
        "description": booking.get("description", ""),
        "address": booking.get("address", ""),
        "city": booking.get("city"),
        "latitude": booking.get("latitude"),
        "longitude": booking.get("longitude"),
        "category": booking.get("category"),
        "status": TaskStatus.ASSIGNED,
        "scheduled_date": booking.get("date", ""),
        "scheduled_time": booking.get("time", ""),
        "estimated_price": booking.get("total_price") or booking.get("estimated_price"),
        "total_price": booking.get("total_price", 0),
        "photos": booking.get("problem_photos") or [],
        "allow_offers": booking.get("allow_offers", True),
        "accepted_at": now,
        "created_at": now,
        "updated_at": now,
    }
    await db.tasks.insert_one(task_doc)

    # Notify client about acceptance (booking-collection fallback path)
    if booking.get("client_id"):
        await notify_user(
            booking["client_id"],
            "booking_accepted",
            "The pro accepted the order",
            f"The pro confirmed the task \"{booking.get('title') or 'Order'}\".",
            related_id=task_id,
            related_type="booking",
        )

    return {"message": "Booking accepted", "status": BookingStatus.ASSIGNED, "task_id": new_task_id, "new_task_id": new_task_id}


def _fmt12(hhmm: str) -> str:
    """Format a 24h 'HH:MM' string as US 12h (e.g. '9:00 AM'). Best-effort."""
    try:
        h_str, m = str(hhmm).split(":")
        h = int(h_str)
        ampm = "PM" if h >= 12 else "AM"
        h = h % 12 or 12
        return f"{h}:{m} {ampm}"
    except Exception:
        return str(hhmm)


def _add_minutes(hhmm: str, hours: float) -> str:
    """Add `hours` (may be fractional, e.g. 1.5) to an 'HH:MM' time, clamped to 23:59."""
    try:
        h_str, m_str = str(hhmm).split(":")
        total = int(h_str) * 60 + int(m_str) + int(round(float(hours) * 60))
        total = max(0, min(total, 23 * 60 + 59))
        return f"{total // 60:02d}:{total % 60:02d}"
    except Exception:
        return str(hhmm)


class TaskScheduleRequest(BaseModel):
    date: Optional[str] = None            # YYYY-MM-DD; defaults to the task's date
    start_time: str                        # "HH:MM"
    duration_hours: float                  # supports 0.5 steps


@api_router.post("/tasks/{task_id}/schedule")
async def schedule_task(
    task_id: str,
    req: TaskScheduleRequest,
    current_user: User = Depends(get_current_user),
):
    """Executor confirms (or reschedules) the date/time window for a task.
    The confirmed window is blocked in the executor's calendar so other
    clients cannot book the same slot, and the client is notified."""
    if current_user.role != UserRole.PROVIDER:
        raise HTTPException(status_code=403, detail="Only providers can schedule tasks")

    task = await _resolve_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    real_task_id = task["task_id"]

    if task.get("provider_id") != current_user.user_id:
        raise HTTPException(status_code=403, detail="This task is not assigned to you")

    date = (req.date or task.get("confirmed_date") or task.get("scheduled_date") or task.get("date") or "").strip()[:10]
    if not date:
        raise HTTPException(status_code=400, detail="A date is required")
    start = (req.start_time or "").strip()
    if not re.match(r"^\d{1,2}:\d{2}$", start):
        raise HTTPException(status_code=400, detail="A valid start time (HH:MM) is required")
    _sh, _sm = int(start.split(":")[0]), int(start.split(":")[1])
    if _sh > 23 or _sm > 59:
        raise HTTPException(status_code=400, detail="A valid start time (HH:MM) is required")
    dur = float(req.duration_hours or 0)
    if dur <= 0:
        raise HTTPException(status_code=400, detail="Duration must be greater than 0")
    if _sh * 60 + _sm + int(round(dur * 60)) > 23 * 60 + 59:
        raise HTTPException(status_code=400, detail="The appointment would run past midnight — pick an earlier start or shorter duration")
    end = _add_minutes(start, dur)

    was_confirmed = bool(task.get("schedule_confirmed"))
    now = datetime.now(timezone.utc)
    updates = {
        "confirmed_date": date,
        "confirmed_start_time": start,
        "confirmed_end_time": end,
        "duration_hours": dur,
        "schedule_confirmed": True,
        "scheduled_date": date,
        "scheduled_time": start,
        "updated_at": now,
    }
    await db.tasks.update_one({"task_id": real_task_id}, {"$set": updates})
    if task.get("booking_id"):
        await db.bookings.update_one(
            {"booking_id": task["booking_id"]},
            {"$set": {
                "confirmed_date": date, "confirmed_start_time": start,
                "confirmed_end_time": end, "duration_hours": dur,
                "schedule_confirmed": True, "date": date, "time": start,
            }},
        )

    client_id = task.get("client_id") or task.get("user_id")
    if client_id:
        title = "Appointment rescheduled" if was_confirmed else "Appointment confirmed"
        verb = "rescheduled" if was_confirmed else "scheduled"
        msg = (f"The pro {verb} \"{task.get('title') or 'your task'}\" for "
               f"{date}, {_fmt12(start)}–{_fmt12(end)}.")
        await notify_user(
            client_id, "task_scheduled", title, msg,
            related_id=task.get("booking_id") or real_task_id, related_type="booking",
        )

    return {
        "message": "Schedule saved", "task_id": real_task_id,
        "confirmed_date": date, "confirmed_start_time": start,
        "confirmed_end_time": end, "duration_hours": dur,
        "rescheduled": was_confirmed,
    }


async def _resolve_task(task_id: str):
    """Find task in tasks collection, falling back to booking_id lookup."""
    task = await db.tasks.find_one({"task_id": task_id}, {"_id": 0})
    if task:
        return task
    # Maybe task_id is actually a booking_id — look up the task created from it
    task = await db.tasks.find_one({"booking_id": task_id}, {"_id": 0})
    if task:
        return task
    return None

@api_router.post("/tasks/{task_id}/on-the-way")
async def task_on_the_way(task_id: str, current_user: User = Depends(get_current_user)):
    """Executor marks they are on the way"""
    if current_user.role != UserRole.PROVIDER:
        raise HTTPException(status_code=403, detail="Only providers can update task status")

    task = await _resolve_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    real_task_id = task["task_id"]

    if task.get("provider_id") != current_user.user_id:
        raise HTTPException(status_code=403, detail="This task is not assigned to you")

    now = datetime.now(timezone.utc)
    await db.tasks.update_one(
        {"task_id": real_task_id},
        {"$set": {"status": TaskStatus.ON_THE_WAY, "on_the_way_at": now, "updated_at": now}}
    )
    if task.get("booking_id"):
        await db.bookings.update_one(
            {"booking_id": task["booking_id"]},
            {"$set": {"status": BookingStatus.ON_THE_WAY, "on_the_way_at": now}}
        )
    # Notify client
    client_id = task.get("client_id") or task.get("user_id")
    if client_id:
        await notify_user(
            client_id,
            "task_on_the_way",
            "The pro is on the way",
            f"The pro is heading to your order \"{task.get('title') or 'Task'}\".",
            related_id=task.get("booking_id") or real_task_id,
            related_type="booking",
        )
    return {"message": "Status updated: On the way", "status": TaskStatus.ON_THE_WAY, "task_id": real_task_id}

@api_router.post("/tasks/{task_id}/start")
async def start_task(task_id: str, current_user: User = Depends(get_current_user)):
    """Executor starts working on the task"""
    if current_user.role != UserRole.PROVIDER:
        raise HTTPException(status_code=403, detail="Only providers can start tasks")

    task = await _resolve_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    real_task_id = task["task_id"]

    if task.get("provider_id") != current_user.user_id:
        raise HTTPException(status_code=403, detail="This task is not assigned to you")

    if task["status"] not in [TaskStatus.ASSIGNED, TaskStatus.ON_THE_WAY]:
        raise HTTPException(status_code=400, detail="Task cannot be started in current status")

    now = datetime.now(timezone.utc)
    await db.tasks.update_one(
        {"task_id": real_task_id},
        {"$set": {
            "status": TaskStatus.STARTED,
            "started_at": now,
            "updated_at": now
        }}
    )

    if task.get("booking_id"):
        await db.bookings.update_one(
            {"booking_id": task["booking_id"]},
            {"$set": {"status": BookingStatus.STARTED, "started_at": now}}
        )

    # Notify client work has started
    client_id = task.get("client_id") or task.get("user_id")
    if client_id:
        await notify_user(
            client_id,
            "task_started",
            "Work has started",
            f"The pro has started working on \"{task.get('title') or 'Task'}\".",
            related_id=task.get("booking_id") or real_task_id,
            related_type="booking",
        )

    return {"message": "Task started", "status": TaskStatus.STARTED, "task_id": real_task_id}


# Fields that must NOT carry over when cloning a task into a fresh "Accepted" follow-up.
_FOLLOWUP_STRIP_FIELDS = {
    "_id", "task_id", "booking_id", "status", "created_at", "updated_at",
    "accepted_at", "on_the_way_at", "started_at", "completed_at",
    "actual_hours", "billable_hours", "minimum_hours",
    "final_price", "labor_cost", "platform_fee", "provider_payout",
    "materials_cost", "expenses", "provider_notes", "provider_comments",
    "payment_status", "paid_at", "paid_amount", "delivered_at",
    "loyalty_awarded", "review_id", "rating", "dispute_id",
}


async def _clone_task_as_followup(task: Dict[str, Any], provider_id: str, now: datetime,
                                  followup_date: Optional[str] = None,
                                  followup_time: Optional[str] = None) -> Dict[str, Any]:
    """Create a fresh follow-up task+booking in ASSIGNED ("Accepted") status, keeping the
    same client, provider, category, address and rate. Purely additive — does not touch the
    original task. Optionally sets the scheduled date/time for the follow-up visit.
    Returns {new_task_id, new_booking_id}."""
    new_booking_id = f"booking_{uuid.uuid4().hex[:16]}"
    new_task_id = f"task_{uuid.uuid4().hex[:16]}"

    def _fresh(base: Dict[str, Any]) -> Dict[str, Any]:
        d = {k: v for k, v in base.items() if k not in _FOLLOWUP_STRIP_FIELDS}
        title = d.get("title") or "Task"
        if not str(title).startswith("(Follow-up)"):
            d["title"] = f"(Follow-up) {title}"
        d["provider_id"] = provider_id
        d["status"] = None  # set by caller per collection
        d["accepted_at"] = now
        d["created_at"] = now
        d["updated_at"] = now
        d["payment_status"] = "pending"
        d["followup_of_booking"] = task.get("booking_id")
        d["followup_of_task"] = task.get("task_id")
        d["is_followup"] = True
        return d

    # Clone the booking (client-facing source of truth) — prefer the original booking doc.
    orig_booking = None
    if task.get("booking_id"):
        orig_booking = await db.bookings.find_one({"booking_id": task["booking_id"]})
    booking_base = orig_booking or task
    booking_clone = _fresh(dict(booking_base))
    booking_clone["booking_id"] = new_booking_id
    booking_clone["status"] = BookingStatus.ASSIGNED
    if followup_date is not None:
        booking_clone["date"] = followup_date
        booking_clone["scheduled_date"] = followup_date
    if followup_time is not None:
        booking_clone["time"] = followup_time
        booking_clone["scheduled_time"] = followup_time
    await db.bookings.insert_one(booking_clone)

    # Clone the task (provider status-flow mirror).
    task_clone = _fresh(dict(task))
    task_clone["task_id"] = new_task_id
    task_clone["booking_id"] = new_booking_id
    task_clone["status"] = TaskStatus.ASSIGNED
    if followup_date is not None:
        task_clone["scheduled_date"] = followup_date
    if followup_time is not None:
        task_clone["scheduled_time"] = followup_time
    await db.tasks.insert_one(task_clone)

    return {"new_task_id": new_task_id, "new_booking_id": new_booking_id}



@api_router.post("/tasks/{task_id}/complete")
async def complete_task(
    task_id: str,
    completion: TaskComplete,
    current_user: User = Depends(get_current_user)
):
    """Executor completes the task with details"""
    if current_user.role != UserRole.PROVIDER:
        raise HTTPException(status_code=403, detail="Only providers can complete tasks")

    task = await _resolve_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    real_task_id = task["task_id"]

    if task.get("provider_id") != current_user.user_id:
        raise HTTPException(status_code=403, detail="This task is not assigned to you")

    if task["status"] not in [TaskStatus.STARTED, TaskStatus.ON_THE_WAY, TaskStatus.ASSIGNED, TaskStatus.HOLD_PLACED, "on_the_way", "started", "assigned"]:
        raise HTTPException(status_code=400, detail=f"Task must be in progress to complete (current: {task['status']})")

    now = datetime.now(timezone.utc)
    # Auto-calculate actual hours from started_at if not provided
    actual_hours = completion.actual_hours
    if not actual_hours and task.get("started_at"):
        delta = now - task["started_at"].replace(tzinfo=timezone.utc) if task["started_at"].tzinfo is None else now - task["started_at"]
        actual_hours = round(delta.total_seconds() / 3600, 2)

    notes = completion.provider_notes or completion.provider_comments
    materials = completion.materials_cost or completion.expenses or 0.0

    # Calculate executor's gross earnings (labor + materials).
    # Platform commission is added ON TOP for the client (commission_paid_by=client by default),
    # OR deducted from executor's gross (commission_paid_by=executor) — controlled by admin.
    hourly_rate = task.get("hourly_rate") or task.get("provider_hourly_rate") or 0.0
    # Minimum billable hours: first hour (or provider's higher minimum) is charged
    # in full; time beyond that is prorated per-minute (actual_hours has minute precision).
    prov = await db.executor_profiles.find_one({"user_id": current_user.user_id}, {"_id": 0, "minimum_hours": 1})
    min_hours = max(1.0, float((prov or {}).get("minimum_hours") or 1.0))
    billable = max(min_hours, round(float(actual_hours or 0), 2))
    labor_cost = round(billable * hourly_rate, 2)
    executor_total = round(labor_cost + materials, 2)

    # Resolve commission rate: prefer booking snapshot → category → settings → 15%
    commission_rate = float(task.get("commission_rate_snapshot") or 0)
    if not commission_rate and task.get("category_id"):
        cat = await db.categories.find_one({"category_id": task["category_id"]}, {"_id": 0, "commission_rate": 1})
        commission_rate = float((cat or {}).get("commission_rate") or 0)
    if not commission_rate:
        commission_rate = 15.0

    int_keys = await _get_integration_keys()
    commission_paid_by = (int_keys.get("commission_paid_by") or "client").lower()

    commission_amount = round(executor_total * (commission_rate / 100.0), 2)
    if commission_paid_by == "executor":
        final_price = executor_total
        provider_payout = round(executor_total - commission_amount, 2)
    else:
        # commission added on top — client pays more, executor gets full amount
        final_price = round(executor_total + commission_amount, 2)
        provider_payout = executor_total
    platform_fee = commission_amount

    await db.tasks.update_one(
        {"task_id": real_task_id},
        {"$set": {
            "status": TaskStatus.COMPLETED_PENDING_PAYMENT,
            "completed_at": now,
            "actual_hours": actual_hours,
            "billable_hours": billable,
            "minimum_hours": min_hours,
            "materials_cost": materials,
            "expenses": materials,
            "provider_notes": notes,
            "provider_comments": notes,
            "final_price": final_price,
            "labor_cost": labor_cost,
            "platform_fee": platform_fee,
            "commission_rate_snapshot": commission_rate,
            "commission_paid_by": commission_paid_by,
            "provider_payout": provider_payout,
            "updated_at": now
        }}
    )

    if task.get("booking_id"):
        await db.bookings.update_one(
            {"booking_id": task["booking_id"]},
            {"$set": {
                "status": BookingStatus.COMPLETED_PENDING_PAYMENT,
                "completed_at": now,
                "actual_hours": actual_hours
            }}
        )

    # Send notification to client about payment required (in-app + email + SMS)
    client_id = task.get("client_id") or task.get("user_id")
    if client_id:
        await notify_user(
            client_id,
            "payment_required",
            "Payment for the task",
            f"The pro finished the work. Hours worked: {actual_hours} hr. Please pay the invoice.",
            related_id=task.get("booking_id") or real_task_id,
            related_type="booking",
        )

    # "Task not completed" — clone this task as a fresh Accepted follow-up for both parties.
    followup = None
    if completion.create_followup:
        try:
            followup = await _clone_task_as_followup(
                task, current_user.user_id, now,
                followup_date=completion.followup_date, followup_time=completion.followup_time)
            title = task.get("title") or "the task"
            if client_id:
                await notify_user(
                    client_id, "task_assigned", "Follow-up visit scheduled",
                    f"The pro created a follow-up task to finish \"{title}\". It's in your Accepted tasks.",
                    related_id=followup["new_booking_id"], related_type="booking",
                    channels=["inapp", "push"],
                )
            await notify_user(
                current_user.user_id, "task_assigned", "Follow-up task created",
                f"A follow-up task for \"{title}\" was added to your Accepted tasks.",
                related_id=followup["new_task_id"], related_type="task",
                channels=["inapp"],
            )
        except Exception as ex:
            logger.warning("Follow-up clone failed for %s: %s", real_task_id, ex)

    resp = {"message": "Task completed", "status": TaskStatus.COMPLETED_PENDING_PAYMENT, "actual_hours": actual_hours}
    if followup:
        resp["followup_task_id"] = followup["new_task_id"]
        resp["followup_created"] = True
    return resp

@api_router.post("/tasks/{task_id}/decline")
async def decline_task(
    task_id: str,
    reason: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user)
):
    """Executor declines the task before or after accepting"""
    if current_user.role != UserRole.PROVIDER:
        raise HTTPException(status_code=403, detail="Only providers can decline tasks")

    task = await db.tasks.find_one({"task_id": task_id}, {"_id": 0})
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    # Allow decline if assigned to this provider OR if task is posted/offering (provider browsing)
    if task.get("provider_id") and task["provider_id"] != current_user.user_id:
        raise HTTPException(status_code=403, detail="This task is not assigned to you")

    declinable = [TaskStatus.ASSIGNED, TaskStatus.POSTED, TaskStatus.OFFERING, "hold_placed"]
    if task["status"] not in declinable:
        raise HTTPException(status_code=400, detail="Task cannot be declined at this stage")

    if not reason or not reason.strip():
        raise HTTPException(status_code=422, detail="Reason for declining is required")

    await db.tasks.update_one(
        {"task_id": task_id},
        {"$set": {
            "status": TaskStatus.DECLINED,
            "provider_comments": reason.strip(),
            "declined_at": datetime.utcnow().isoformat() + "Z",
            "declined_by": current_user.user_id,
        }}
    )

    # Set booking to declined so client sees the status, but allow re-posting
    if task.get("booking_id"):
        await db.bookings.update_one(
            {"booking_id": task["booking_id"]},
            {"$set": {
                "status": "declined",
                "provider_id": None,
                "decline_reason": reason.strip(),
                "declined_at": datetime.utcnow().isoformat() + "Z",
            }}
        )

    # Notify client the executor declined
    client_id = task.get("client_id") or task.get("user_id")
    if client_id:
        await notify_user(
            client_id,
            "booking_declined",
            "The pro declined the order",
            f"Unfortunately, the pro declined the task. Reason: {reason.strip()}. You can choose another pro.",
            related_id=task.get("booking_id") or task_id,
            related_type="booking",
        )

    return {"message": "Task declined", "status": TaskStatus.DECLINED, "reason": reason.strip()}


def _to_utc_dt(v) -> Optional[datetime]:
    """Coerce a stored created_at (datetime or ISO string) into a tz-aware UTC datetime."""
    if not v:
        return None
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    try:
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception:
        return None


async def _auto_decline_task(task: Dict[str, Any], reason: str):
    """Release a stale unaccepted task on the provider's behalf and notify the client."""
    task_id = task.get("task_id")
    now_iso = datetime.now(timezone.utc).isoformat()
    await db.tasks.update_one({"task_id": task_id}, {"$set": {
        "status": TaskStatus.DECLINED,
        "provider_comments": reason,
        "declined_at": now_iso,
        "declined_by": task.get("provider_id"),
        "auto_declined": True,
    }})
    if task.get("booking_id"):
        await db.bookings.update_one({"booking_id": task["booking_id"]}, {"$set": {
            "status": "declined", "provider_id": None, "decline_reason": reason, "declined_at": now_iso,
        }})
    client_id = task.get("client_id") or task.get("user_id")
    if client_id:
        try:
            await notify_user(client_id, "booking_declined", "The pro declined the order",
                              "The pro didn't accept in time, so the order was released. You can choose another pro.",
                              related_id=task.get("booking_id") or task_id, related_type="booking")
        except Exception:
            pass
    # Best-effort 10-point penalty to the provider.
    pid = task.get("provider_id")
    if pid:
        try:
            u = await db.users.find_one({"user_id": pid}, {"_id": 0, "loyalty_points": 1})
            if u and isinstance(u.get("loyalty_points"), (int, float)):
                await db.users.update_one({"user_id": pid}, {"$set": {"loyalty_points": max(0, int(u["loyalty_points"]) - 10)}})
        except Exception:
            pass


@api_router.get("/provider/pending-alert")
async def provider_pending_alert(current_user: User = Depends(get_current_user)):
    """Banner data for the provider: oldest unaccepted task (elapsed time) + pause state."""
    if current_user.role != UserRole.PROVIDER:
        return {"has_pending": False, "search_paused": False}
    now = datetime.now(timezone.utc)
    tasks = await db.tasks.find(
        {"provider_id": current_user.user_id, "status": "pending_acceptance"},
        {"_id": 0, "task_id": 1, "title": 1, "created_at": 1},
    ).sort("created_at", 1).to_list(50)
    u = await db.users.find_one({"user_id": current_user.user_id}, {"_id": 0, "search_paused": 1, "paused_reason": 1}) or {}
    oldest = None
    if tasks:
        t0 = tasks[0]
        dt = _to_utc_dt(t0.get("created_at")) or now
        oldest = {
            "task_id": t0["task_id"],
            "title": t0.get("title") or "New task",
            "created_at": dt.isoformat(),
            "elapsed_seconds": max(0, int((now - dt).total_seconds())),
        }
    return {
        "has_pending": bool(tasks),
        "count": len(tasks),
        "oldest": oldest,
        "search_paused": bool(u.get("search_paused")),
        "paused_reason": u.get("paused_reason"),
    }


@api_router.post("/provider/pause")
async def provider_pause(current_user: User = Depends(get_current_user)):
    """Provider hides themselves from search (manual pause)."""
    if current_user.role != UserRole.PROVIDER:
        raise HTTPException(status_code=403, detail="Only providers")
    await db.users.update_one({"user_id": current_user.user_id}, {"$set": {
        "search_paused": True, "paused_reason": "manual", "paused_at": datetime.now(timezone.utc).isoformat(),
    }})
    return {"search_paused": True, "paused_reason": "manual"}


@api_router.post("/provider/unpause")
async def provider_unpause(current_user: User = Depends(get_current_user)):
    """Provider reappears in search. If paused automatically for not accepting a
    task in time, the stale unaccepted task(s) are released (auto-declined)."""
    if current_user.role != UserRole.PROVIDER:
        raise HTTPException(status_code=403, detail="Only providers")
    u = await db.users.find_one({"user_id": current_user.user_id}, {"_id": 0, "paused_reason": 1}) or {}
    released = 0
    if u.get("paused_reason") == "auto_unaccepted":
        now = datetime.now(timezone.utc)
        stale = await db.tasks.find(
            {"provider_id": current_user.user_id, "status": "pending_acceptance"}, {"_id": 0},
        ).to_list(100)
        for t in stale:
            dt = _to_utc_dt(t.get("created_at"))
            if dt and (now - dt).total_seconds() >= 24 * 3600:
                await _auto_decline_task(t, "Not accepted within 24h — auto-released on reactivation")
                released += 1
    await db.users.update_one({"user_id": current_user.user_id}, {"$set": {
        "search_paused": False, "paused_reason": None, "paused_at": None,
    }})
    return {"search_paused": False, "released_tasks": released}


@api_router.get("/admin/tasks")
async def admin_get_tasks(
    status: Optional[str] = None,
    provider_id: Optional[str] = None,
    client_id: Optional[str] = None,
    category: Optional[str] = None,
    limit: int = 100,
    skip: int = 0,
    current_user: User = Depends(require_admin)
):
    """Admin: get all tasks with optional filters"""
    query: dict = {}
    if status:
        query["status"] = status
    if provider_id:
        query["provider_id"] = provider_id
    if client_id:
        query["client_id"] = client_id
    if category:
        query["category"] = category
    tasks = await db.tasks.find(query, {"_id": 0}).sort("created_at", -1).skip(skip).limit(limit).to_list(limit)
    # Enrich with client and provider names
    for t in tasks:
        if t.get("client_id"):
            c = await db.users.find_one({"user_id": t["client_id"]}, {"_id": 0, "name": 1, "email": 1, "phone": 1})
            t["client"] = c or {}
        if t.get("provider_id"):
            p = await db.users.find_one({"user_id": t["provider_id"]}, {"_id": 0, "name": 1, "email": 1, "phone": 1})
            t["provider"] = p or {}
    total = await db.tasks.count_documents(query)
    return {"tasks": tasks, "total": total}


@api_router.post("/admin/tasks/{task_id}/payment-reminder")
async def admin_payment_reminder(task_id: str, current_user: User = Depends(require_admin)):
    """Admin: send the client a 'please pay' reminder (in-app + email + Telegram + push)."""
    task = await db.tasks.find_one({"task_id": task_id}, {"_id": 0}) or await db.bookings.find_one({"booking_id": task_id}, {"_id": 0})
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    client_id = task.get("client_id") or task.get("user_id")
    if not client_id:
        raise HTTPException(status_code=400, detail="No client on this task")
    amount = task.get("final_price") or task.get("total_price") or 0
    svc = task.get("title") or task.get("category") or "your order"
    await notify_user(
        client_id, "payment_reminder", "Payment reminder",
        f"Your order \"{svc}\" is completed and awaiting payment of ${float(amount):.0f}. "
        f"Please complete the payment to your pro. Thank you!",
        related_id=task.get("task_id") or task_id, related_type="task",
    )
    return {"ok": True, "client_id": client_id, "amount": float(amount)}

@api_router.post("/admin/tasks/{task_id}/block")
async def admin_block_task(task_id: str, blocked: bool = True, current_user: User = Depends(require_admin)):
    """Admin: block/unblock a task. A blocked task's chat is closed for the
    client and provider (admin can still message); it is flagged 'Blocked'."""
    task = await db.tasks.find_one({"task_id": task_id}, {"_id": 0})
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    await db.tasks.update_one(
        {"task_id": task_id},
        {"$set": {
            "admin_blocked": bool(blocked),
            "blocked_at": datetime.now(timezone.utc).isoformat() if blocked else None,
        }},
    )
    return {"task_id": task_id, "admin_blocked": bool(blocked)}


@api_router.delete("/admin/tasks/{task_id}")
async def admin_delete_task(
    task_id: str,
    current_user: User = Depends(require_admin)
):
    """Admin: delete a task"""
    result = await db.tasks.delete_one({"task_id": task_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Task not found")
    return {"message": "Task deleted"}

@api_router.patch("/admin/tasks/{task_id}/status")
async def admin_change_task_status(
    task_id: str,
    status: str,
    actual_hours: Optional[float] = None,
    final_price: Optional[float] = None,
    current_user: User = Depends(require_admin)
):
    """Admin: change task status, hours, and price"""
    task = await db.tasks.find_one({"task_id": task_id}, {"_id": 0})
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    upd: dict = {"status": status}
    if actual_hours is not None:
        upd["actual_hours"] = actual_hours
        rate = task.get("hourly_rate", 0)
        upd["labor_cost"] = round(actual_hours * rate, 2)
        if final_price is None:
            upd["final_price"] = round(actual_hours * rate + task.get("materials_cost", 0), 2)
    if final_price is not None:
        upd["final_price"] = final_price
    await db.tasks.update_one({"task_id": task_id}, {"$set": upd})
    return {"message": "Updated", "task_id": task_id, "status": status}

@api_router.put("/admin/tasks/{task_id}")
async def admin_update_task(
    task_id: str,
    due_date: Optional[str] = None,
    due_time: Optional[str] = None,
    custom_price: Optional[float] = None,
    provider_id: Optional[str] = None,
    address: Optional[str] = None,
    notes: Optional[str] = None,
    current_user: User = Depends(require_admin)
):
    """Admin can update task details including time, price, and reassign"""
    task = await db.tasks.find_one({"task_id": task_id}, {"_id": 0})
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    update_data = {}
    if due_date is not None:
        update_data["due_date"] = due_date
    if due_time is not None:
        update_data["due_time"] = due_time
    if custom_price is not None:
        update_data["custom_price"] = custom_price
    if provider_id is not None:
        update_data["provider_id"] = provider_id
        update_data["status"] = TaskStatus.ASSIGNED  # Reset status when reassigning
    if address is not None:
        update_data["address"] = address
    if notes is not None:
        update_data["notes"] = notes

    if not update_data:
        raise HTTPException(status_code=400, detail="No fields to update")

    await db.tasks.update_one(
        {"task_id": task_id},
        {"$set": update_data}
    )

    # Update booking if linked and provider changed
    if provider_id and task.get("booking_id"):
        await db.bookings.update_one(
            {"booking_id": task["booking_id"]},
            {"$set": {"provider_id": provider_id, "status": BookingStatus.ASSIGNED}}
        )

    updated_task = await db.tasks.find_one({"task_id": task_id}, {"_id": 0})
    return updated_task

# Message Routes
@api_router.post("/messages")
async def send_message(message_data: MessageCreate, current_user: User = Depends(get_current_user)):
    message_id = f"message_{uuid.uuid4().hex[:12]}"
    message = Message(
        message_id=message_id,
        from_user_id=current_user.user_id,
        **message_data.dict()
    )

    await db.messages.insert_one(message.dict())
    _text_preview = (getattr(message_data, "text", None) or "").strip()
    _preview = (_text_preview or ("[photo]" if getattr(message_data, "image_url", None) else "[attachment]"))[:300]
    if current_user.role not in [UserRole.ADMIN, UserRole.MODERATOR]:
        asyncio.create_task(_notify_admins_telegram(
            f"💬 <b>New chat message</b>\nFrom: {current_user.name} ({current_user.role})\n{_preview[:200]}"))
    else:
        # Admin/support -> user: notify the recipient by in-app + email + push +
        # Telegram. Each channel is used only if it is set up in the user's account.
        _to = getattr(message_data, "to_user_id", None)
        if _to and _to != current_user.user_id:
            _sender = (getattr(current_user, "name", None) or "").strip() or "Ono-Fix Support"
            asyncio.create_task(notify_user(
                _to, "chat_message",
                f"New message from {_sender}",
                _preview,
                related_id=current_user.user_id, related_type="chat",
                channels=["inapp", "email", "push", "telegram"],
            ))
    return message.dict()

@api_router.get("/messages")
async def get_messages(with_user_id: Optional[str] = None, current_user: User = Depends(get_current_user)):
    if with_user_id:
        # Get conversation with specific user
        query = {
            "$or": [
                {"from_user_id": current_user.user_id, "to_user_id": with_user_id},
                {"from_user_id": with_user_id, "to_user_id": current_user.user_id}
            ]
        }
    else:
        # Get all messages
        query = {
            "$or": [
                {"from_user_id": current_user.user_id},
                {"to_user_id": current_user.user_id}
            ]
        }

    messages = await db.messages.find(query, {"_id": 0}).sort("created_at", 1).to_list(100)
    return messages

@api_router.put("/messages/{message_id}/read")
async def mark_message_read(message_id: str, current_user: User = Depends(get_current_user)):
    await db.messages.update_one(
        {"message_id": message_id, "to_user_id": current_user.user_id},
        {"$set": {"read": True}}
    )
    return {"message": "Message marked as read"}


@api_router.get("/tasks/{task_id}/messages")
async def get_task_messages(task_id: str, current_user: User = Depends(get_current_user)):
    """Get all messages for a task (group chat)"""
    # Resolve task to check access
    task = await _resolve_task(task_id)
    if not task:
        # Try bookings
        booking = await db.bookings.find_one({"booking_id": task_id}, {"_id": 0})
        if not booking:
            raise HTTPException(status_code=404, detail="Task not found")
        task = booking

    # Access check: client, provider, admin, moderator
    is_admin = current_user.role in [UserRole.ADMIN, UserRole.MODERATOR]
    is_client = task.get("client_id") == current_user.user_id
    is_provider = task.get("provider_id") == current_user.user_id
    if not (is_admin or is_client or is_provider):
        raise HTTPException(status_code=403, detail="Access denied")

    messages = await db.messages.find(
        {"task_id": {"$in": [task_id, task.get("task_id", task_id)]}},
        {"_id": 0}
    ).sort("created_at", 1).to_list(500)

    # Enrich with sender info
    for msg in messages:
        sender = await db.users.find_one({"user_id": msg["from_user_id"]}, {"_id": 0, "password_hash": 0})
        if sender:
            msg["sender"] = {"name": sender.get("name",""), "role": sender.get("role",""), "picture": sender.get("picture")}

    return messages

@api_router.post("/tasks/{task_id}/messages")
async def send_task_message(task_id: str, body: MessageCreate, current_user: User = Depends(get_current_user)):
    """Send a message in task group chat"""
    task = await _resolve_task(task_id)
    if not task:
        booking = await db.bookings.find_one({"booking_id": task_id}, {"_id": 0})
        if not booking:
            raise HTTPException(status_code=404, detail="Task not found")
        task = booking

    real_task_id = task.get("task_id", task_id)
    is_admin = current_user.role in [UserRole.ADMIN, UserRole.MODERATOR]
    is_client = task.get("client_id") == current_user.user_id
    is_provider = task.get("provider_id") == current_user.user_id
    if not (is_admin or is_client or is_provider):
        raise HTTPException(status_code=403, detail="Access denied")

    # Chat is closed for the client and provider once the task is declined/cancelled
    # or completed & fully paid. Admin/support can still message.
    CLOSED_TASK_STATUSES = {"declined", "rejected", "cancelled", "canceled",
                            "cancelled_by_client", "cancelled_by_tasker", "paid"}
    if not is_admin and task.get("status") in CLOSED_TASK_STATUSES:
        raise HTTPException(status_code=403, detail="This chat is closed for this task.")
    if not is_admin and task.get("admin_blocked"):
        raise HTTPException(status_code=403, detail="This task has been blocked by support.")

    msg_id = f"msg_{uuid.uuid4().hex[:12]}"
    msg = {
        "message_id": msg_id,
        "task_id": real_task_id,
        "from_user_id": current_user.user_id,
        "text": body.text,
        "image_url": body.image_url,
        "read": False,
        "created_at": datetime.now(timezone.utc),
    }
    await db.messages.insert_one(msg)
    msg.pop("_id", None)

    # Enrich with sender
    msg["sender"] = {"name": current_user.name, "role": current_user.role, "picture": getattr(current_user, "picture", None)}
    _preview = (body.text or "[photo]")[:300]

    # Notify the OTHER party (so an unanswered message reaches them by
    # in-app + email + Telegram + push, with a deep link to the chat).
    recipients: List[str] = []
    if is_client and task.get("provider_id"):
        recipients.append(task["provider_id"])
    elif is_provider and task.get("client_id"):
        recipients.append(task["client_id"])
    elif is_admin:
        for rid in (task.get("provider_id"), task.get("client_id")):
            if rid:
                recipients.append(rid)
    for rid in recipients:
        if rid and rid != current_user.user_id:
            asyncio.create_task(notify_user(
                rid, "chat_message",
                f"New message from {current_user.name}",
                _preview,
                related_id=real_task_id, related_type="task",
            ))

    # Keep admins informed of client/provider chatter.
    if current_user.role not in [UserRole.ADMIN, UserRole.MODERATOR]:
        asyncio.create_task(_notify_admins_telegram(
            f"💬 <b>New chat message</b>\nFrom: {current_user.name} ({current_user.role})\nTask: {real_task_id}\n{_preview}"))
    return msg

@api_router.get("/messages/unread-count")
async def get_unread_messages_count(current_user: User = Depends(get_current_user)):
    """Get total count of unread task messages for current user"""
    uid = current_user.user_id
    # Find all tasks where user is client or provider
    tasks_cursor = db.tasks.find(
        {"$or": [{"client_id": uid}, {"provider_id": uid}]},
        {"task_id": 1, "_id": 0}
    )
    task_ids = [t["task_id"] async for t in tasks_cursor]
    if not task_ids:
        return {"unread_count": 0}
    count = await db.messages.count_documents({
        "task_id": {"$in": task_ids},
        "from_user_id": {"$ne": uid},
        "read": False
    })
    return {"unread_count": count}

@api_router.post("/tasks/{task_id}/messages/read")
async def mark_task_messages_read(task_id: str, current_user: User = Depends(get_current_user)):
    """Mark all messages in a task as read for current user"""
    task = await _resolve_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    real_task_id = task.get("task_id", task_id)
    uid = current_user.user_id
    await db.messages.update_many(
        {"task_id": real_task_id, "from_user_id": {"$ne": uid}, "read": False},
        {"$set": {"read": True}}
    )
    return {"ok": True}

@api_router.post("/tasks/{task_id}/pay")
async def pay_task(task_id: str, payment_data: dict, current_user: User = Depends(get_current_user)):
    """Client pays for completed task"""
    task = await _resolve_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    real_task_id = task["task_id"]

    if task.get("client_id") != current_user.user_id:
        raise HTTPException(status_code=403, detail="Only the client can pay")

    if task["status"] != TaskStatus.COMPLETED_PENDING_PAYMENT:
        raise HTTPException(status_code=400, detail="Task is not awaiting payment")

    now = datetime.now(timezone.utc)
    payment_method = payment_data.get("payment_method", "unknown")

    await db.tasks.update_one(
        {"task_id": real_task_id},
        {"$set": {
            "status": TaskStatus.PAID,
            "paid_at": now,
            "payment_method": payment_method,
            "updated_at": now
        }}
    )
    if task.get("booking_id"):
        await db.bookings.update_one(
            {"booking_id": task["booking_id"]},
            {"$set": {"status": BookingStatus.PAID, "paid_at": now, "payment_method": payment_method}}
        )

    return {"message": "Payment confirmed", "status": "paid", "paid_at": now.isoformat()}


# ─── Moderator Management ──────────────────────────────────────────────────────
AVAILABLE_MODULES = [
    "tasks", "bookings", "users", "payments", "reviews",
    "messages", "services", "analytics", "settings"
]

@api_router.post("/admin/users/{user_id}/set-moderator")
async def set_moderator(user_id: str, current_user: User = Depends(get_current_user)):
    """Admin promotes a user to moderator role"""
    if current_user.role != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Only admin can manage moderators")

    user = await db.users.find_one({"user_id": user_id}, {"_id": 0})
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    await db.users.update_one(
        {"user_id": user_id},
        {"$set": {
            "role": UserRole.MODERATOR,
            "moderator_modules": AVAILABLE_MODULES,  # full access by default
            "promoted_to_moderator_at": datetime.now(timezone.utc),
            "promoted_by": current_user.user_id
        }}
    )
    return {"message": "User promoted to moderator", "modules": AVAILABLE_MODULES}

@api_router.post("/admin/users/{user_id}/remove-moderator")
async def remove_moderator(user_id: str, current_user: User = Depends(get_current_user)):
    """Admin removes moderator role"""
    if current_user.role != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Only admin can manage moderators")

    await db.users.update_one(
        {"user_id": user_id},
        {"$set": {"role": UserRole.CLIENT, "moderator_modules": []}}
    )
    return {"message": "Moderator role removed"}

@api_router.put("/admin/users/{user_id}/moderator-modules")
async def update_moderator_modules(
    user_id: str,
    modules: List[str],
    current_user: User = Depends(get_current_user)
):
    """Admin updates which modules a moderator can access"""
    if current_user.role != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Only admin can manage moderators")

    invalid = [m for m in modules if m not in AVAILABLE_MODULES]
    if invalid:
        raise HTTPException(status_code=400, detail=f"Invalid modules: {invalid}")

    await db.users.update_one(
        {"user_id": user_id},
        {"$set": {"moderator_modules": modules, "updated_at": datetime.now(timezone.utc)}}
    )
    return {"message": "Modules updated", "modules": modules}

@api_router.put("/admin/users/{user_id}/role")
async def change_user_role(user_id: str, payload: Dict[str, Any] = Body(...), current_user: User = Depends(get_current_user)):
    """Admin changes a user's role to any of: client, provider, admin, moderator, support."""
    if current_user.role != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Only admin can change user roles")

    new_role = (payload.get("role") or "").strip().lower()
    valid_roles = [r.value for r in UserRole]
    if new_role not in valid_roles:
        raise HTTPException(status_code=400, detail=f"Invalid role. Must be one of: {valid_roles}")

    if user_id == current_user.user_id:
        raise HTTPException(status_code=400, detail="You cannot change your own role")

    user = await db.users.find_one({"user_id": user_id}, {"_id": 0})
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    update: Dict[str, Any] = {
        "role": new_role,
        "role_updated_at": datetime.now(timezone.utc),
        "role_updated_by": current_user.user_id,
    }
    # Role-specific side effects
    if new_role == UserRole.MODERATOR.value:
        # Grant full module access by default if none set yet
        if not user.get("moderator_modules"):
            update["moderator_modules"] = AVAILABLE_MODULES
    else:
        # Leaving moderator clears module grants
        update["moderator_modules"] = []

    await db.users.update_one({"user_id": user_id}, {"$set": update})
    return {"message": "Role updated", "role": new_role, "moderator_modules": update.get("moderator_modules", [])}


@api_router.get("/admin/moderators")
async def get_moderators(current_user: User = Depends(get_current_user)):
    """Get all moderators with their module access"""
    if current_user.role != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Only admin can view moderators")

    mods = await db.users.find(
        {"role": UserRole.MODERATOR},
        {"_id": 0, "password_hash": 0}
    ).to_list(100)
    return mods

@api_router.get("/admin/available-modules")
async def get_available_modules(current_user: User = Depends(get_current_user)):
    """Get list of all available modules"""
    if current_user.role not in [UserRole.ADMIN, UserRole.MODERATOR]:
        raise HTTPException(status_code=403, detail="Access denied")
    return {"modules": AVAILABLE_MODULES}

# Review Routes
@api_router.post("/reviews")
async def create_review(review_data: ReviewCreate, current_user: User = Depends(get_current_user)):
    # Get booking — try by booking_id first, then by task_id (task may have been created from booking)
    booking = await db.bookings.find_one({"booking_id": review_data.booking_id}, {"_id": 0})
    if not booking:
        # Maybe review_data.booking_id is actually a task_id — look up the task and get its booking_id
        task_doc = await db.tasks.find_one({"task_id": review_data.booking_id}, {"_id": 0})
        if task_doc and task_doc.get("booking_id"):
            booking = await db.bookings.find_one({"booking_id": task_doc["booking_id"]}, {"_id": 0})
        if not booking:
            # Last resort: treat task as a virtual booking
            if task_doc:
                booking = task_doc
                booking["booking_id"] = task_doc["task_id"]
            else:
                raise HTTPException(status_code=404, detail="Booking not found")

    if booking.get("client_id") != current_user.user_id:
        raise HTTPException(status_code=403, detail="Only the client can review")

    if not booking.get("provider_id"):
        raise HTTPException(status_code=400, detail="No provider assigned to this booking")

    # Check if already reviewed
    existing_review = await db.reviews.find_one({"booking_id": booking["booking_id"]})
    if existing_review:
        raise HTTPException(status_code=400, detail="Booking already reviewed")

    review_id = f"review_{uuid.uuid4().hex[:12]}"
    review = Review(
        review_id=review_id,
        booking_id=booking["booking_id"],
        client_id=current_user.user_id,
        provider_id=booking["provider_id"],
        rating=review_data.rating,
        comment=review_data.comment,
        tip_amount=review_data.tip_amount
    )

    await db.reviews.insert_one(review.dict())

    # If tip provided, update task and booking with tip_amount
    if review_data.tip_amount and review_data.tip_amount > 0:
        now = datetime.now(timezone.utc)
        await db.bookings.update_one(
            {"booking_id": booking["booking_id"]},
            {"$set": {"tip_amount": review_data.tip_amount, "updated_at": now}}
        )
        # Also update the linked task if any
        task_to_update = await db.tasks.find_one({"booking_id": booking["booking_id"]}, {"_id": 0})
        if task_to_update:
            await db.tasks.update_one(
                {"task_id": task_to_update["task_id"]},
                {"$set": {"tip_amount": review_data.tip_amount, "updated_at": now}}
            )

    return review.dict()

@api_router.get("/reviews/provider/{provider_id}")
async def get_provider_reviews(provider_id: str):
    reviews = await db.reviews.find({"provider_id": provider_id}, {"_id": 0}).to_list(100)

    # Calculate average rating
    if reviews:
        avg_rating = sum(r["rating"] for r in reviews) / len(reviews)
    else:
        avg_rating = 0

    return {
        "reviews": reviews,
        "average_rating": round(avg_rating, 2),
        "total_reviews": len(reviews)
    }

@api_router.put("/reviews/{review_id}")
async def update_review(review_id: str, review_data: ReviewUpdate, current_user: User = Depends(require_admin)):
    """Admin can edit any review"""
    update_dict = review_data.dict(exclude_unset=True)
    if not update_dict:
        raise HTTPException(status_code=400, detail="No fields to update")

    result = await db.reviews.update_one(
        {"review_id": review_id},
        {"$set": update_dict}
    )

    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Review not found")

    updated_review = await db.reviews.find_one({"review_id": review_id}, {"_id": 0})
    return updated_review

@api_router.delete("/reviews/{review_id}")
async def delete_review(review_id: str, current_user: User = Depends(require_admin)):
    """Admin can delete any review"""
    result = await db.reviews.delete_one({"review_id": review_id})

    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Review not found")

    return {"message": "Review deleted successfully"}

# Executor Profile Routes
@api_router.post("/profile/executor")
async def create_executor_profile(profile_data: ExecutorProfileCreate, request: Request, current_user: User = Depends(get_current_user)):
    """Create or update executor profile"""
    if current_user.role not in [UserRole.PROVIDER, UserRole.ADMIN]:
        raise HTTPException(status_code=403, detail="Only providers can create profiles")
    _payload = profile_data.dict()
    try:
        await _externalize_profile_photos(_payload, current_user.user_id, _public_base(request))
    except Exception as e:
        logger.error("photo upload failed: %s", e)
        raise HTTPException(status_code=502, detail="Photo upload failed, please try again")
    _was_set = set(profile_data.model_fields_set)
    for _k in ("portfolio_photos", "skills"):
        if _k in _was_set:
            setattr(profile_data, _k, _payload[_k])

    # Check if profile already exists
    existing_profile = await db.executor_profiles.find_one({"user_id": current_user.user_id}, {"_id": 0})

    if existing_profile:
        # Update existing profile
        update_dict = profile_data.dict(exclude_unset=True)
        update_dict["updated_at"] = datetime.now(timezone.utc)

        await db.executor_profiles.update_one(
            {"user_id": current_user.user_id},
            {"$set": update_dict}
        )

        if _WAITLIST_TRIGGER_FIELDS & set(update_dict.keys()):
            asyncio.create_task(_notify_waitlist_matches(current_user.user_id))

        updated_profile = await db.executor_profiles.find_one({"user_id": current_user.user_id}, {"_id": 0})
        return updated_profile
    else:
        # Create new profile
        profile_id = f"profile_{uuid.uuid4().hex[:12]}"
        profile = ExecutorProfile(
            profile_id=profile_id,
            user_id=current_user.user_id,
            **profile_data.dict()
        )

        await db.executor_profiles.insert_one(profile.dict())
        return profile.dict()

@api_router.get("/profile/executor/{user_id}")
async def get_executor_profile(user_id: str, request: Request, current_user: Optional[User] = Depends(get_current_user_optional)):
    """Get executor profile by user_id.

    Prices shown to CLIENTS/guests include the platform commission; the profile
    owner and admins see the raw (net) rates they set themselves.
    """
    # Inline base64 photos are swapped for per-photo URLs server-side (DB link is slow).
    _long = lambda v: {"$gt": [{"$strLenBytes": {"$ifNull": [v, ""]}}, _AVATAR_INLINE_MAX]}
    rows = await db.executor_profiles.aggregate([
        {"$match": {"user_id": user_id}},
        {"$limit": 1},
        {"$project": {"_id": 0, "certifications": 0}},
        {"$addFields": {
            "portfolio_photos": {"$map": {"input": {"$ifNull": ["$portfolio_photos", []]}, "as": "p",
                                          "in": {"$cond": [_long("$$p"), {"$concat": ["__PHOTO__", {"$toString": {"$strLenBytes": "$$p"}}]}, "$$p"]}}},
            "skills": {"$map": {"input": {"$ifNull": ["$skills", []]}, "as": "sk", "in": {"$cond": [
                {"$and": [{"$eq": [{"$type": "$$sk"}, "object"]}, {"$isArray": "$$sk.photos"}]},
                {"$mergeObjects": ["$$sk", {"photos": {"$map": {"input": "$$sk.photos", "as": "ph", "in": {"$cond": [
                    {"$eq": [{"$type": "$$ph"}, "object"]},
                    {"$mergeObjects": ["$$ph", {"uri": {"$cond": [_long("$$ph.uri"), {"$concat": ["__PHOTO__", {"$toString": {"$strLenBytes": "$$ph.uri"}}]}, "$$ph.uri"]}}]},
                    "$$ph"]}}}}]},
                "$$sk"]}}},
        }},
    ]).to_list(1)
    profile = rows[0] if rows else None
    if not profile:
        raise HTTPException(status_code=404, detail="Profile not found")
    _base = _avatar_base_url(request)
    profile["portfolio_photos"] = [
        f"{_base}/api/executors/{user_id}/photo/p/{i}?v={ph[9:]}" if isinstance(ph, str) and ph.startswith("__PHOTO__") else ph
        for i, ph in enumerate(profile.get("portfolio_photos") or [])
    ]
    for si, sk in enumerate(profile.get("skills") or []):
        if isinstance(sk, dict) and isinstance(sk.get("photos"), list):
            for pi, ph in enumerate(sk["photos"]):
                if isinstance(ph, dict) and str(ph.get("uri") or "").startswith("__PHOTO__"):
                    ph["uri"] = f"{_base}/api/executors/{user_id}/photo/s/{si}/{pi}?v={ph['uri'][9:]}"

    # Get user details
    user = (await db.users.aggregate([
        {"$match": {"user_id": user_id}}, {"$limit": 1},
        {"$project": {"_id": 0, "password_hash": 0, "payment_methods": 0, "saved_addresses": 0}},
        {"$addFields": {"picture": _light_picture_expr()}},
    ]).to_list(1) or [None])[0]
    if user:
        _resolve_avatar_urls([user], request)

    # Get reviews
    reviews = await db.reviews.find({"provider_id": user_id}, {"_id": 0}).to_list(100)
    avg_rating = sum(r["rating"] for r in reviews) / len(reviews) if reviews else 0

    # Merge user lat/lng into profile if profile doesn't have them
    merged_lat = profile.get("latitude") or (user.get("latitude") if user else None)
    merged_lng = profile.get("longitude") or (user.get("longitude") if user else None)
    merged_radius = profile.get("service_radius_km")

    is_owner = bool(current_user and current_user.user_id == user_id)
    is_admin = bool(current_user and current_user.role == UserRole.ADMIN)
    prices_include_commission = False
    if not (is_owner or is_admin):
        profile = await _apply_client_pricing_to_profile(profile)
        prices_include_commission = True

    return {
        **profile,
        "latitude": merged_lat,
        "longitude": merged_lng,
        "service_radius_km": merged_radius,
        "prices_include_commission": prices_include_commission,
        "user": user,
        "average_rating": round(avg_rating, 2),
        "total_reviews": len(reviews)
    }

@api_router.get("/profile/executor")
async def get_my_executor_profile(current_user: User = Depends(get_current_user)):
    """Get current user's executor profile"""
    profile = await db.executor_profiles.find_one({"user_id": current_user.user_id}, {"_id": 0})
    if not profile:
        raise HTTPException(status_code=404, detail="Profile not found. Create one first.")

    return profile

@api_router.put("/profile/executor")
async def update_executor_profile(profile_data: ExecutorProfileUpdate, request: Request, current_user: User = Depends(get_current_user)):
    """Update executor profile"""
    if current_user.role not in [UserRole.PROVIDER, UserRole.ADMIN]:
        raise HTTPException(status_code=403, detail="Only providers can update profiles")

    update_dict = profile_data.dict(exclude_unset=True)
    if not update_dict:
        raise HTTPException(status_code=400, detail="No fields to update")

    update_dict["updated_at"] = datetime.now(timezone.utc)
    try:
        await _externalize_profile_photos(update_dict, current_user.user_id, _public_base(request))
    except Exception as e:
        logger.error("photo upload failed: %s", e)
        raise HTTPException(status_code=502, detail="Photo upload failed, please try again")
    if "portfolio_photos" in update_dict and "skills" in update_dict:
        update_dict["photos_optimized"] = True

    # Upsert: if the user became a provider (e.g. role changed by an admin) but
    # has no executor profile yet, create it on first save instead of erroring.
    result = await db.executor_profiles.update_one(
        {"user_id": current_user.user_id},
        {
            "$set": update_dict,
            "$setOnInsert": {
                "user_id": current_user.user_id,
                "created_at": datetime.now(timezone.utc),
            },
        },
        upsert=True,
    )

    if _WAITLIST_TRIGGER_FIELDS & set(update_dict.keys()):
        asyncio.create_task(_notify_waitlist_matches(current_user.user_id))

    updated_profile = await db.executor_profiles.find_one({"user_id": current_user.user_id}, {"_id": 0})
    return updated_profile

# ==================== PROVIDER PRICE WITH COMMISSION ====================

@api_router.get("/provider/tasks")
async def get_provider_tasks_with_prices(current_user: User = Depends(get_current_user)):
    """Get provider's tasks with commission-adjusted prices"""
    if current_user.role != UserRole.PROVIDER:
        raise HTTPException(status_code=403, detail="Only providers can access this endpoint")

    # Get admin settings for commission
    settings = await db.admin_settings.find_one({"settings_id": "global_settings"}, {"_id": 0})
    commission_percent = 0
    if settings and settings.get("apply_admin_commission"):
        commission_percent = settings.get("admin_commission_percentage", 0)

    # Get tasks for this provider
    tasks = await db.tasks.find(
        {"provider_id": current_user.user_id},
        {"_id": 0}
    ).sort("created_at", -1).to_list(100)

    # Add commission info to each task
    for task in tasks:
        original_price = task.get("estimated_price", 0) or task.get("final_price", 0) or 0
        commission_amount = original_price * (commission_percent / 100)
        provider_earnings = original_price - commission_amount

        task["original_price"] = original_price
        task["commission_percent"] = commission_percent
        task["commission_amount"] = round(commission_amount, 2)
        task["provider_earnings"] = round(provider_earnings, 2)

        # Get booking info (exclude heavy base64 fields like problem_photos)
        if task.get("booking_id"):
            booking = await db.bookings.find_one(
                {"booking_id": task["booking_id"]},
                {"_id": 0, "problem_photos": 0}
            )
            if booking:
                task["booking"] = booking

    return {
        "tasks": tasks,
        "commission_percent": commission_percent
    }

@api_router.get("/executors")
async def get_all_executors(request: Request, current_user: User = Depends(get_current_user)):
    """Get list of all executors/providers with optimized queries"""
    # Use aggregation pipeline to avoid N+1 queries
    pipeline = [
        {"$match": {"role": "provider", "is_blocked": False}},
        {"$lookup": {
            "from": "executor_profiles",
            "localField": "user_id",
            "foreignField": "user_id",
            "as": "profile"
        }},
        {"$lookup": {
            "from": "reviews",
            "localField": "user_id",
            "foreignField": "provider_id",
            "as": "reviews"
        }},
        {"$addFields": {
            "profile": {"$arrayElemAt": ["$profile", 0]},
            "total_reviews": {"$size": "$reviews"},
            "average_rating": {
                "$cond": {
                    "if": {"$gt": [{"$size": "$reviews"}, 0]},
                    "then": {"$avg": "$reviews.rating"},
                    "else": 0
                }
            }
        }},
        {"$project": {
            "_id": 0,
            "password_hash": 0,
            "payment_methods": 0,
            "saved_addresses": 0,
            "reviews": 0,
            "profile._id": 0,
            "profile.portfolio_photos": 0,
            "profile.skills.photos": 0,
            "profile.certifications": 0,
        }},
        {"$addFields": {"picture": _light_picture_expr()}},
    ]

    result = await db.users.aggregate(pipeline).to_list(1000)
    _resolve_avatar_urls(result, request)

    # Round average ratings
    for executor in result:
        if executor.get("average_rating"):
            executor["average_rating"] = round(executor["average_rating"], 2)

    return JSONResponse(content=clean_bson(result))


# ── Skill ↔ Category map (mirrors front-end SKILL_CATEGORIES) ────────
# An executor matches a `category` when at least one of their skills
# belongs to that category. Lower-case lookup; supports both Ukrainian
# display names and English ids (`furniture_assembly`, etc.).
SKILL_TO_CATEGORIES = {
    # assembly
    "збірка меблів": "assembly", "furniture_assembly": "assembly",
    "збірка ikea": "assembly", "ikea_assembly": "assembly",
    "монтаж полиць": "assembly", "shelving": "assembly",
    "збірка шаф": "assembly", "wardrobe": "assembly",
    "офісні меблі": "assembly", "office_furniture": "assembly",
    "монтаж телевізора": "assembly", "tv_mount": "assembly",
    # cleaning
    "прибирання будинку": "cleaning", "home_cleaning": "cleaning",
    "прибирання офісу": "cleaning", "office_cleaning": "cleaning",
    "генеральне прибирання": "cleaning", "deep_cleaning": "cleaning",
    "прибирання при переїзді": "cleaning", "move_in_out": "cleaning",
    "миття вікон": "cleaning", "window_cleaning": "cleaning",
    "чищення килимів": "cleaning", "carpet_cleaning": "cleaning",
    # home_improvements
    "встановлення техніки": "home_improvements", "appliance_install": "home_improvements",
    "ремонт дверей та меблів": "home_improvements", "door_repair": "home_improvements",
    "фарбування": "home_improvements", "painting": "home_improvements",
    "укладання плитки": "home_improvements", "tiling": "home_improvements",
    "укладання підлоги": "home_improvements", "flooring": "home_improvements",
    "гіпсокартон": "home_improvements", "drywall": "home_improvements",
    "сантехніка": "home_improvements", "plumbing": "home_improvements",
    "електрика": "home_improvements", "electrical": "home_improvements",
    # moving
    "допомога з переїздом": "moving", "moving_help": "moving",
    "пакування речей": "moving", "packing": "moving",
    "перенесення меблів": "moving", "furniture_moving": "moving",
    "доставка": "moving", "delivery": "moving",
    "вивіз сміття": "moving", "junk_removal": "moving",
    # outdoor
    "догляд за газоном": "outdoor", "lawn_care": "outdoor",
    "прибирання снігу": "outdoor", "snow_removal": "outdoor",
    "садівництво": "outdoor", "garden_planting": "outdoor",
    "миття під тиском": "outdoor", "pressure_washing": "outdoor",
    "встановлення огорожі": "outdoor", "fence_install": "outdoor",
    # personal
    "доручення": "personal", "errand": "personal",
    "шопінг-асистент": "personal", "shopping": "personal",
    "догляд за тваринами": "personal", "pet_care": "personal",
    "допомога літнім людям": "personal", "elderly_help": "personal",
    # it_tech
    "налаштування комп'ютера": "it_tech", "computer_setup": "it_tech",
    "налаштування smart tv": "it_tech", "tv_setup": "it_tech",
    "ремонт телефонів": "it_tech", "phone_repair": "it_tech",
    "налаштування мережі": "it_tech", "network_setup": "it_tech",
    "відновлення даних": "it_tech", "data_recovery": "it_tech",
    # events
    "організація заходів": "events", "event_setup": "events",
    "фотографія": "events", "photography": "events",
    "допомога на кухні": "events", "catering_help": "events",
    "бармен": "events", "bartending": "events",
    # other
    "майстер на всі руки": "other", "handyman": "other",
    "репетиторство": "other", "tutoring": "other",
    "переклад": "other", "translation": "other",
    "водій": "other", "driving": "other",
}


def _skill_matches_category(skill_value: Any, target_category: Optional[str]) -> bool:
    """True if a skill belongs to the given category. Empty target → True."""
    if not target_category:
        return True
    target = str(target_category).lower().strip()
    if isinstance(skill_value, dict):
        cat_id = (skill_value.get("category_id") or "").lower().strip()
        if cat_id and cat_id == target:
            return True
        name = (skill_value.get("name") or skill_value.get("label") or "").lower().strip()
    else:
        name = str(skill_value).lower().strip()
    return SKILL_TO_CATEGORIES.get(name) == target


# Statuses that count as "work actually done" for ranking hours.
_RANKING_DONE_STATUSES = ["completed_pending_payment", "paid"]

# Review star → ranking-hours mapping.
_REVIEW_STAR_HOURS = {5: 5, 4: 3, 3: 1, 2: -1, 1: -2}
_NEW_PROVIDER_BOOST_DAYS = 3


async def _compute_category_ranking(category: str, provider_ids: List[str]):
    """Return (hours_map, adj_map, bonus_map) for the given category, keyed by provider_id.

    hours_map  = sum of actual_hours from completed/paid bookings in this category.
    adj_map    = review adjustment: 5★+5, 4★+3, 3★+1, 2★-1, 1★-2 hours; plus an
                 extra -5 when a 1-2★ review also has written text (negative review).
    bonus_map  = manual/admin + referral bonus hours (ranking_adjustments), incl.
                 category-specific rows AND global rows (category == "*").
    ranking score = hours + adj + bonus. Score may go negative (per product decision)."""
    hours_map: Dict[str, float] = {}
    adj_map: Dict[str, float] = {}
    bonus_map: Dict[str, float] = {}
    if not category or not provider_ids:
        return hours_map, adj_map, bonus_map
    # 1. Worked hours per provider in this category
    try:
        hours_rows = await db.bookings.aggregate([
            {"$match": {
                "provider_id": {"$in": provider_ids},
                "category": category,
                "status": {"$in": _RANKING_DONE_STATUSES},
            }},
            {"$group": {"_id": "$provider_id", "hours": {"$sum": {"$ifNull": ["$actual_hours", 0]}}}},
        ]).to_list(5000)
        for r in hours_rows:
            hours_map[r["_id"]] = round(float(r.get("hours") or 0), 2)
    except Exception as e:
        logger.warning("ranking hours aggregation failed: %s", e)
    # 2. Review adjustment per provider in this category (join reviews -> bookings)
    try:
        adj_rows = await db.reviews.aggregate([
            {"$match": {"provider_id": {"$in": provider_ids}}},
            {"$lookup": {"from": "bookings", "localField": "booking_id",
                         "foreignField": "booking_id", "as": "bk"}},
            {"$addFields": {"cat": {"$arrayElemAt": ["$bk.category", 0]}}},
            {"$match": {"cat": category}},
            {"$addFields": {
                "star_h": {"$switch": {"branches": [
                    {"case": {"$eq": ["$rating", 5]}, "then": 5},
                    {"case": {"$eq": ["$rating", 4]}, "then": 3},
                    {"case": {"$eq": ["$rating", 3]}, "then": 1},
                    {"case": {"$eq": ["$rating", 2]}, "then": -1},
                    {"case": {"$eq": ["$rating", 1]}, "then": -2},
                ], "default": 0}},
                "neg_pen": {"$cond": [{"$and": [
                    {"$lte": ["$rating", 2]},
                    {"$gt": [{"$strLenCP": {"$ifNull": ["$comment", ""]}}, 0]},
                ]}, -5, 0]},
            }},
            {"$group": {"_id": "$provider_id", "adj": {"$sum": {"$add": ["$star_h", "$neg_pen"]}}}},
        ]).to_list(5000)
        for r in adj_rows:
            adj_map[r["_id"]] = round(float(r.get("adj") or 0), 2)
    except Exception as e:
        logger.warning("ranking review aggregation failed: %s", e)
    # 3. Manual/admin + referral bonus hours (category-specific OR global "*")
    try:
        bonus_rows = await db.ranking_adjustments.aggregate([
            {"$match": {"provider_id": {"$in": provider_ids},
                        "$or": [{"category": category}, {"category": "*"}]}},
            {"$group": {"_id": "$provider_id", "h": {"$sum": {"$ifNull": ["$hours", 0]}}}},
        ]).to_list(5000)
        for r in bonus_rows:
            bonus_map[r["_id"]] = round(float(r.get("h") or 0), 2)
    except Exception as e:
        logger.warning("ranking bonus aggregation failed: %s", e)
    return hours_map, adj_map, bonus_map


def _is_new_provider_boosted(created_at) -> bool:
    """True if the provider registered within the boost window (top of list)."""
    if not created_at:
        return False
    try:
        if isinstance(created_at, str):
            dt = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
        else:
            dt = created_at
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - dt).days < _NEW_PROVIDER_BOOST_DAYS
    except Exception:
        return False


def _skill_category(skill_value: Any) -> Optional[str]:
    """Resolve a single skill (string or dict) to its category id."""
    if isinstance(skill_value, dict):
        cid = (skill_value.get("category_id") or "").lower().strip()
        if cid:
            return cid
        name = (skill_value.get("name") or skill_value.get("label") or "").lower().strip()
    else:
        name = str(skill_value or "").lower().strip()
    return SKILL_TO_CATEGORIES.get(name)


async def _category_ratings(category: str, provider_ids: List[str]) -> Dict[str, tuple]:
    """Per-category average rating + review count, keyed by provider_id."""
    out: Dict[str, tuple] = {}
    if not category or not provider_ids:
        return out
    try:
        rows = await db.reviews.aggregate([
            {"$match": {"provider_id": {"$in": provider_ids}}},
            {"$lookup": {"from": "bookings", "localField": "booking_id",
                         "foreignField": "booking_id", "as": "bk"}},
            {"$addFields": {"cat": {"$arrayElemAt": ["$bk.category", 0]}}},
            {"$match": {"cat": category}},
            {"$group": {"_id": "$provider_id", "avg": {"$avg": "$rating"}, "cnt": {"$sum": 1}}},
        ]).to_list(5000)
        for r in rows:
            out[r["_id"]] = (round(float(r.get("avg") or 0), 2), int(r.get("cnt") or 0))
    except Exception as e:
        logger.warning("category ratings aggregation failed: %s", e)
    return out


async def _get_category_provider_ids(category: str) -> List[Dict[str, Any]]:
    """All active, visible providers who offer at least one skill in this category.
    Returns lightweight user rows: {user_id, name, created_at}."""
    if not category:
        return []
    profiles = await db.executor_profiles.find({}, {"_id": 0, "user_id": 1, "skills": 1}).to_list(20000)
    pids = [p["user_id"] for p in profiles
            if any(_skill_matches_category(s, category) for s in (p.get("skills") or []))]
    if not pids:
        return []
    users = await db.users.find(
        {"user_id": {"$in": pids}, "role": "provider", "is_blocked": False,
         "hidden_from_clients": {"$ne": True}},
        {"_id": 0, "user_id": 1, "name": 1, "created_at": 1},
    ).to_list(20000)
    return users


async def _category_ranking_rows(category: str) -> List[Dict[str, Any]]:
    """Full ranking for a category (all active providers), sorted by score desc.
    Score = worked hours + review adjustment + bonus hours."""
    users = await _get_category_provider_ids(category)
    pids = [u["user_id"] for u in users]
    if not pids:
        return []
    hours_map, adj_map, bonus_map = await _compute_category_ranking(category, pids)
    ratings = await _category_ratings(category, pids)
    rows = []
    for u in users:
        uid = u["user_id"]
        wh = hours_map.get(uid, 0.0)
        radj = adj_map.get(uid, 0.0)
        bon = bonus_map.get(uid, 0.0)
        avg, cnt = ratings.get(uid, (0.0, 0))
        rows.append({
            "provider_id": uid,
            "name": u.get("name"),
            "worked_hours": round(wh, 2),
            "review_adjustment": round(radj, 2),
            "bonus_hours": round(bon, 2),
            "score": round(wh + radj + bon, 2),
            "average_rating": avg,
            "reviews_count": cnt,
        })
    rows.sort(key=lambda r: -r["score"])
    for i, r in enumerate(rows):
        r["position"] = i + 1
    return rows


async def _add_ranking_adjustment(provider_id: str, category: Optional[str], hours: float,
                                   source: str, reason: str, created_by: Optional[str]):
    """Record a ranking-hours adjustment (category id or '*' for global/all categories)."""
    doc = {
        "adj_id": f"radj_{uuid.uuid4().hex[:12]}",
        "provider_id": provider_id,
        "category": (category or "*"),
        "hours": round(float(hours), 2),
        "source": source,            # admin | referral_bonus
        "reason": reason,
        "created_by": created_by,
        "created_at": datetime.now(timezone.utc),
    }
    await db.ranking_adjustments.insert_one(doc)
    return doc


PROVIDER_REFERRAL_BONUS_HOURS = 5.0  # +5h to BOTH providers, global (all categories)


@api_router.get("/provider/ranking")
async def get_provider_ranking(current_user: User = Depends(get_current_user)):
    """Provider's own ranking dashboard: for each active category — worked hours,
    bonus hours, review rating, position in the client-facing list, and how many
    hours are needed to climb to 1st / 2nd place."""
    if current_user.role != UserRole.PROVIDER:
        raise HTTPException(status_code=403, detail="Providers only")
    uid = current_user.user_id
    profile = await db.executor_profiles.find_one({"user_id": uid}, {"_id": 0, "skills": 1})
    skills = (profile or {}).get("skills") or []
    cats: List[str] = []
    for s in skills:
        c = _skill_category(s)
        if c and c not in cats:
            cats.append(c)
    cat_docs = {c["category_id"]: c for c in await db.categories.find({}, {"_id": 0}).to_list(500)}

    out_cats = []
    total_bonus = 0.0
    for c in cats:
        rows = await _category_ranking_rows(c)
        me = next((r for r in rows if r["provider_id"] == uid), None)
        if not me:
            continue
        pos = me["position"]
        leader_score = rows[0]["score"] if rows else me["score"]
        hours_to_first = round(max(0.0, leader_score - me["score"]) + (0.01 if pos > 1 else 0.0), 2) if pos > 1 else 0.0
        hours_to_second = 0.0
        if pos > 2 and len(rows) > 1:
            hours_to_second = round(max(0.0, rows[1]["score"] - me["score"]) + 0.01, 2)
        total_bonus += me["bonus_hours"]
        out_cats.append({
            "category_id": c,
            "category_name": (cat_docs.get(c) or {}).get("name") or c,
            "worked_hours": me["worked_hours"],
            "bonus_hours": me["bonus_hours"],
            "review_adjustment": me["review_adjustment"],
            "total_score": me["score"],
            "average_rating": me["average_rating"],
            "reviews_count": me["reviews_count"],
            "position": pos,
            "total_providers": len(rows),
            "leader_score": leader_score,
            "hours_to_first": hours_to_first,
            "hours_to_second": hours_to_second,
        })

    code = await _ensure_referral_code(uid)
    return {
        "categories": out_cats,
        "total_bonus_hours": round(total_bonus, 2),
        "referral_bonus_hours": PROVIDER_REFERRAL_BONUS_HOURS,
        "referral_code": code,
        "referral_link": f"https://ono-fix.com/?ref={code}",
    }


@api_router.get("/admin/providers/{user_id}/ranking")
async def admin_get_provider_ranking(user_id: str, current_user: User = Depends(require_admin)):
    """Admin view of a provider's active categories with current worked/bonus hours,
    so the admin can add or subtract ranking hours per category (or globally)."""
    user = await db.users.find_one({"user_id": user_id}, {"_id": 0, "user_id": 1, "name": 1, "role": 1})
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    profile = await db.executor_profiles.find_one({"user_id": user_id}, {"_id": 0, "skills": 1})
    skills = (profile or {}).get("skills") or []
    cats: List[str] = []
    for s in skills:
        c = _skill_category(s)
        if c and c not in cats:
            cats.append(c)
    cat_docs = {c["category_id"]: c for c in await db.categories.find({}, {"_id": 0}).to_list(500)}

    out_cats = []
    for c in cats:
        hours_map, adj_map, bonus_map = await _compute_category_ranking(c, [user_id])
        wh = hours_map.get(user_id, 0.0)
        radj = adj_map.get(user_id, 0.0)
        bon = bonus_map.get(user_id, 0.0)
        out_cats.append({
            "category_id": c,
            "category_name": (cat_docs.get(c) or {}).get("name") or c,
            "worked_hours": round(wh, 2),
            "review_adjustment": round(radj, 2),
            "bonus_hours": round(bon, 2),
            "total_score": round(wh + radj + bon, 2),
        })

    global_bonus = 0.0
    try:
        g = await db.ranking_adjustments.aggregate([
            {"$match": {"provider_id": user_id, "category": "*"}},
            {"$group": {"_id": None, "h": {"$sum": {"$ifNull": ["$hours", 0]}}}},
        ]).to_list(1)
        if g:
            global_bonus = round(float(g[0].get("h") or 0), 2)
    except Exception:
        pass

    history = await db.ranking_adjustments.find(
        {"provider_id": user_id}, {"_id": 0}
    ).sort("created_at", -1).to_list(50)

    return {
        "user_id": user_id,
        "name": user.get("name"),
        "categories": out_cats,
        "global_bonus_hours": global_bonus,
        "history": history,
    }


@api_router.post("/admin/providers/{user_id}/ranking-adjust")
async def admin_adjust_provider_ranking(
    user_id: str,
    payload: Dict[str, Any] = Body(...),
    current_user: User = Depends(require_admin),
):
    """Add or subtract ranking hours for a provider in a specific category
    (category_id) or globally (category == '*' / 'all')."""
    user = await db.users.find_one({"user_id": user_id}, {"_id": 0, "user_id": 1})
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    try:
        hours = float(payload.get("hours"))
    except (TypeError, ValueError):
        raise HTTPException(status_code=422, detail="hours must be a number")
    if hours == 0:
        raise HTTPException(status_code=422, detail="hours cannot be zero")
    category = (payload.get("category") or "*").strip()
    if category.lower() in ("all", "global", ""):
        category = "*"
    reason = (payload.get("reason") or "").strip() or "Admin adjustment"

    await _add_ranking_adjustment(user_id, category, hours, "admin", reason, current_user.user_id)

    scope = "all categories" if category == "*" else category
    try:
        await notify_user(
            user_id, "ranking_adjusted",
            "Your ranking hours were updated",
            f"An admin {'added' if hours > 0 else 'removed'} {abs(hours):g} ranking hour(s) "
            f"({scope}). Reason: {reason}",
            channels=["inapp", "push"],
        )
    except Exception:
        pass
    return {"ok": True, "provider_id": user_id, "category": category, "hours": hours}




async def _log_search_event(*, user_id: Optional[str], service_name: Optional[str],
                            category: Optional[str], city: Optional[str],
                            lat: Optional[float], lng: Optional[float],
                            date: Optional[str], source: str = "pros_search"):
    """Fire-and-forget: record a service search for admin analytics."""
    try:
        if not (service_name or category or city):
            return  # ignore empty/browse-all calls
        category_name = None
        if category:
            cat = await db.categories.find_one({"category_id": category}, {"_id": 0, "name": 1})
            category_name = (cat or {}).get("name")
        await db.search_events.insert_one({
            "event_id": f"srch_{uuid.uuid4().hex[:12]}",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "user_id": user_id,
            "service_name": (service_name or "").strip() or None,
            "category": category,
            "category_name": category_name,
            "city": (city or "").strip() or None,
            "lat": lat,
            "lng": lng,
            "date": date,
            "source": source,
        })
    except Exception as e:
        logger.warning("search event log failed: %s", e)


# Base64 photo fields make profiles multi-MB; search lists never need them.
_SEARCH_PROFILE_EXCLUDE = {"_id": 0, "portfolio_photos": 0, "skills.photos": 0, "certifications": 0}

# Inline base64 avatars are swapped for a cached URL in list endpoints (DB link is slow).
_AVATAR_INLINE_MAX = 2048
_avatar_cache: Dict[str, tuple] = {}


def _light_picture_expr():
    return {"$cond": [
        {"$gt": [{"$strLenBytes": {"$ifNull": ["$picture", ""]}}, _AVATAR_INLINE_MAX]},
        {"$concat": ["__AVATAR__", {"$toString": {"$strLenBytes": "$picture"}}]},
        "$picture",
    ]}


def _avatar_base_url(request: Request) -> str:
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    return f"{proto.split(',')[0].strip()}://{host.split(',')[0].strip()}"


def _resolve_avatar_urls(items: list, request: Request):
    base = _avatar_base_url(request)
    for u in items:
        pic = u.get("picture")
        if isinstance(pic, str) and pic.startswith("__AVATAR__"):
            u["picture"] = f"{base}/api/users/{u.get('user_id')}/avatar?v={pic[10:]}"


_photo_cache: Dict[str, tuple] = {}


def _data_uri_bytes(pic: str):
    import base64 as _b64
    header, _, data = pic.partition(",")
    return (header[5:].split(";")[0] or "image/jpeg"), _b64.b64decode(data)


async def _serve_profile_photo(key: str, user_id: str, expr):
    hit = _photo_cache.get(key)
    if not hit:
        rows = await db.executor_profiles.aggregate([
            {"$match": {"user_id": user_id}}, {"$limit": 1},
            {"$project": {"_id": 0, "v": expr}},
        ]).to_list(1)
        v = rows[0].get("v") if rows else None
        if isinstance(v, dict):
            v = v.get("uri")
        if not isinstance(v, str) or not v:
            raise HTTPException(status_code=404, detail="Photo not found")
        if not v.startswith("data:"):
            from fastapi.responses import RedirectResponse
            return RedirectResponse(v)
        hit = _data_uri_bytes(v)
        if sum(len(x[1]) for x in _photo_cache.values()) > 80_000_000:
            _photo_cache.clear()
        _photo_cache[key] = hit
    return Response(content=hit[1], media_type=hit[0], headers={"Cache-Control": "public, max-age=86400"})


@api_router.get("/executors/{user_id}/schedule")
async def get_executor_schedule(user_id: str, days: int = 14):
    """Pro's working hours and already-booked times per day (local dates) for the booking picker."""
    days = max(1, min(days, 31))
    slots = await db.availability_slots.find(
        {"user_id": user_id, "is_active": {"$ne": False}},
        {"_id": 0, "day_of_week": 1, "specific_date": 1, "start_time": 1, "end_time": 1}).to_list(2000)
    start = datetime.now(timezone.utc) - timedelta(days=1)  # client may be behind UTC
    keys = [(start + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(days + 1)]
    busy_rows = await db.tasks.find(
        {"provider_id": user_id, "confirmed_date": {"$in": keys}, "schedule_confirmed": True,
         "status": {"$nin": ["cancelled", "declined", "completed", "paid", "completed_pending_payment"]}},
        {"_id": 0, "confirmed_date": 1, "confirmed_start_time": 1, "confirmed_end_time": 1}).to_list(500)
    out: Dict[str, Any] = {}
    for k in keys:
        dow = datetime.strptime(k, "%Y-%m-%d").weekday()
        hours = sorted({(sl.get("start_time") or "00:00", sl.get("end_time") or "23:59") for sl in slots
                        if (str(sl["specific_date"])[:10] == k if sl.get("specific_date") else sl.get("day_of_week") == dow)})
        busy = sorted({(b.get("confirmed_start_time") or "00:00", b.get("confirmed_end_time") or "23:59")
                       for b in busy_rows if b.get("confirmed_date") == k})
        out[k] = {"hours": [{"start": a, "end": b} for a, b in hours], "busy": [{"start": a, "end": b} for a, b in busy]}
    return {"has_schedule": bool(slots), "dates": out}


@api_router.get("/executors/{user_id}/photo/p/{idx}")
async def get_portfolio_photo(user_id: str, idx: int, v: str = ""):
    return await _serve_profile_photo(f"{user_id}:p:{idx}:{v}", user_id, {"$arrayElemAt": ["$portfolio_photos", idx]})


@api_router.get("/executors/{user_id}/photo/s/{si}/{pi}")
async def get_skill_photo(user_id: str, si: int, pi: int, v: str = ""):
    expr = {"$let": {"vars": {"sk": {"$arrayElemAt": ["$skills", si]}}, "in": {"$arrayElemAt": ["$$sk.photos", pi]}}}
    return await _serve_profile_photo(f"{user_id}:s:{si}:{pi}:{v}", user_id, expr)


@api_router.get("/users/{user_id}/avatar")
async def get_user_avatar(user_id: str, v: str = ""):
    import base64 as _b64
    hit = _avatar_cache.get(f"{user_id}:{v}")
    if not hit:
        u = await db.users.find_one({"user_id": user_id}, {"_id": 0, "picture": 1}) or {}
        pic = u.get("picture") or ""
        if not pic:
            raise HTTPException(status_code=404, detail="No avatar")
        if not pic.startswith("data:"):
            from fastapi.responses import RedirectResponse
            return RedirectResponse(pic)
        header, _, data = pic.partition(",")
        mime = header[5:].split(";")[0] or "image/jpeg"
        hit = (mime, _b64.b64decode(data))
        if len(_avatar_cache) > 300:
            _avatar_cache.clear()
        _avatar_cache[f"{user_id}:{v}"] = hit
    return Response(content=hit[1], media_type=hit[0], headers={"Cache-Control": "public, max-age=86400"})


@api_router.get("/executors/by-service")
async def get_executors_by_service(
    service_name: Optional[str] = None,
    category: Optional[str] = None,
    city: Optional[str] = None,
    lat: Optional[float] = None,
    lng: Optional[float] = None,
    date: Optional[str] = None,
    time: Optional[str] = None,
    request: Request = None,
    current_user: Optional[User] = Depends(get_current_user_optional)
):
    """Get executors filtered by service/skill AND location.

    Public endpoint — guests (no auth) can also browse executors from the
    landing page booking flow.
    """
    asyncio.create_task(_log_search_event(
        user_id=(current_user.user_id if current_user else None),
        service_name=service_name, category=category, city=city,
        lat=lat, lng=lng, date=date, source="pros_search",
    ))
    settings_doc = await db.settings.find_one({"setting_id": "app_settings"}, {"_id": 0})
    settings = Settings(**settings_doc) if settings_doc else Settings()

    # Per-category commission_rate takes priority over the legacy global
    # admin_commission_percentage so admins can configure markup on a
    # category-by-category basis (e.g. assembly=50%, cleaning=15%).
    commission_percent = 0.0
    if category:
        cat_doc = await db.categories.find_one(
            {"category_id": category},
            {"_id": 0, "commission_rate": 1},
        )
        if cat_doc and cat_doc.get("commission_rate") is not None:
            commission_percent = float(cat_doc["commission_rate"])
    if commission_percent == 0.0 and settings.apply_admin_commission:
        commission_percent = settings.admin_commission_percentage or 0.0

    # Per-skill client pricing: providers see their raw net rate, clients/guests
    # see the price WITH the platform commission. Cache category commissions.
    _is_admin_viewer = bool(current_user and current_user.role == UserRole.ADMIN)
    _comm_cache: Dict[str, float] = {}

    async def _skill_commission(category_id: Optional[str]) -> float:
        key = category_id or "__global__"
        if key not in _comm_cache:
            rate = None
            if category_id:
                cd = await db.categories.find_one({"category_id": category_id}, {"_id": 0, "commission_rate": 1})
                if cd and cd.get("commission_rate") is not None:
                    rate = float(cd["commission_rate"])
            if rate is None:
                rate = float(commission_percent or 0.0)
            _comm_cache[key] = max(0.0, min(rate, 99.0))
        return _comm_cache[key]

    # Batched lookups (one indexed query per collection) instead of per-provider
    # $lookup/$expr pipelines, which scanned tasks/slots for every provider and
    # made this endpoint time out on production data.
    _t0 = _time.monotonic()
    result = await db.users.aggregate([
        {"$match": {"role": "provider", "is_blocked": False, "hidden_from_clients": {"$ne": True}, "search_paused": {"$ne": True}}},
        {"$project": {"_id": 0, "password_hash": 0, "payment_methods": 0, "saved_addresses": 0}},
        {"$addFields": {"picture": _light_picture_expr()}},
    ]).to_list(1000)
    _resolve_avatar_urls(result, request)
    _uids = [u["user_id"] for u in result if u.get("user_id")]
    # Heavy base64 portfolio photos are excluded here; the pro profile step loads them lazily.
    _profiles = {p["user_id"]: p for p in await db.executor_profiles.find({"user_id": {"$in": _uids}}, _SEARCH_PROFILE_EXCLUDE).to_list(2000)}
    _photo_counts = {r["user_id"]: r.get("n", 0) for r in await db.executor_profiles.aggregate([
        {"$match": {"user_id": {"$in": _uids}}},
        {"$project": {"_id": 0, "user_id": 1, "n": {"$size": {"$ifNull": ["$portfolio_photos", []]}}}},
    ]).to_list(2000)}
    logger.info("by-service timing: users+profiles %.2fs (%s providers)", _time.monotonic() - _t0, len(result))
    _rev = {r["_id"]: r for r in await db.reviews.aggregate([
        {"$match": {"provider_id": {"$in": _uids}}},
        {"$group": {"_id": "$provider_id", "n": {"$sum": 1}, "avg": {"$avg": "$rating"}}},
    ]).to_list(2000)}
    _done = {r["_id"]: r["n"] for r in await db.tasks.aggregate([
        {"$match": {"provider_id": {"$in": _uids}, "status": "completed"}},
        {"$group": {"_id": "$provider_id", "n": {"$sum": 1}}},
    ]).to_list(2000)}
    _slots: Dict[str, list] = {}
    for sl in await db.availability_slots.find({"user_id": {"$in": _uids}, "is_active": True}, {"_id": 0}).to_list(20000):
        _slots.setdefault(sl["user_id"], []).append(sl)
    logger.info("by-service timing: reviews+tasks+slots %.2fs", _time.monotonic() - _t0)
    for u in result:
        uid = u.get("user_id")
        r = _rev.get(uid) or {}
        u["profile"] = _profiles.get(uid)
        u["total_reviews"] = r.get("n", 0)
        u["average_rating"] = (r.get("avg") or 0) if r.get("n") else 0
        u["completed_tasks_count"] = _done.get(uid, 0)
        u["availability_slots"] = _slots.get(uid, [])
        if u["profile"] is None:
            u.pop("profile")

    # If the client supplied a city/address but no coordinates (e.g. the
    # browser-side geocoder was blocked, common for guests), geocode it
    # server-side so radius-based provider matching still works.
    if city and (lat is None or lng is None):
        glat, glng = await _geocode_place(str(city))
        if glat is not None:
            lat, lng = glat, glng

    # Pre-fetch confirmed (scheduled) appointments for the selected date so we
    # can hide executors who are already booked for the requested time window.
    busy_by_provider: Dict[str, list] = {}
    if date:
        try:
            _busy = await db.tasks.find(
                {
                    "confirmed_date": str(date)[:10],
                    "schedule_confirmed": True,
                    "status": {"$nin": ["cancelled", "declined", "completed", "paid", "completed_pending_payment"]},
                },
                {"_id": 0, "provider_id": 1, "confirmed_start_time": 1, "confirmed_end_time": 1},
            ).to_list(2000)
            for bt in _busy:
                pid = bt.get("provider_id")
                if pid:
                    busy_by_provider.setdefault(pid, []).append(bt)
        except Exception:
            busy_by_provider = {}

    filtered = []
    for executor in result:
        profile = executor.get("profile") or {}
        # ── Category filter ───────────────────────────────────────────
        # The executor must have at least one skill belonging to the
        # requested category. This prevents an "assembly-only" provider
        # from showing up when the client searches for "home_improvements".
        if category:
            user_skills = profile.get("skills") or []
            if not user_skills:
                # No skills declared — exclude (cannot match any category)
                continue
            if not any(_skill_matches_category(s, category) for s in user_skills):
                continue

        # ── Skill filter ──────────────────────────────────────────────
        if service_name:
            skills = profile.get("skills") or []
            # skills can be list of strings or list of dicts {id, category_id, name, ...}
            skill_names = []
            for s in skills:
                if isinstance(s, dict):
                    # `name` is the human-readable skill (Ukrainian); fall back to label/id
                    skill_names.append((s.get("name") or s.get("label") or s.get("id") or "").lower())
                else:
                    skill_names.append(str(s).lower())
            # Resolve task-like queries (e.g. from AI photo detection:
            # "Switch replacement") to a canonical skill ("Electrical") so it
            # matches provider skills. Idempotent for real skill names.
            svc_lower = (_resolve_canonical_skill(service_name, None) or service_name).lower()
            if not any(svc_lower in s or s in svc_lower for s in skill_names):
                continue

        # ── Location filter ───────────────────────────────────────────
        has_config, covers = _provider_service_match(executor, city, lat, lng)
        # A provider who hasn't configured a service area is hidden from everyone.
        if not has_config:
            continue
        # If the client supplied a location, the provider's area must cover it.
        if (city or (lat is not None and lng is not None)) and not covers:
            continue

        # ── Availability filter (by selected date & time) ─────────────
        # Provider must have an active availability slot for the selected
        # day (and covering the time, if given). Providers who have NOT
        # configured any availability are still shown (not hidden).
        if date:
            try:
                # Stored availability slots use Monday-indexed day_of_week
                # (0=Mon … 6=Sun), so match the requested date the same way.
                dow = datetime.strptime(str(date)[:10], "%Y-%m-%d").isoweekday() - 1  # Mon=0..Sun=6
            except Exception:
                dow = None
            if dow is not None:
                req_date = str(date)[:10]
                slots = executor.get("availability_slots") or []
                if slots:
                    def _slot_ok(sl):
                        if sl.get("is_active") is False:
                            return False
                        sd = sl.get("specific_date")
                        if sd:
                            # one-off slot matches only its exact date
                            if str(sd)[:10] != req_date:
                                return False
                        elif sl.get("day_of_week") != dow:
                            return False
                        if time:
                            st = sl.get("start_time") or "00:00"
                            en = sl.get("end_time") or "23:59"
                            return st <= str(time) < en
                        return True
                    if not any(_slot_ok(s) for s in slots):
                        continue

            # Hide executors already booked (confirmed appointment) over the
            # requested time on this date — the slot is no longer available.
            if time:
                _busy_for_exec = busy_by_provider.get(executor.get("user_id")) or []
                if _busy_for_exec:
                    def _overlaps(bt):
                        st = bt.get("confirmed_start_time") or "00:00"
                        en = bt.get("confirmed_end_time") or "23:59"
                        return st <= str(time) < en
                    if any(_overlaps(bt) for bt in _busy_for_exec):
                        continue

        # ── Admin listing filters ──────────────────────────────────────
        rating = round(executor.get("average_rating") or 0, 2)
        tasks_done = executor.get("completed_tasks_count") or 0
        base_rate = profile.get("hourly_rate") or 0.0

        # Min rating filter
        if settings.executor_min_rating > 0 and rating < settings.executor_min_rating:
            continue
        # Min tasks filter
        if settings.executor_min_tasks > 0 and tasks_done < settings.executor_min_tasks:
            continue
        # Max price filter
        if settings.executor_max_price > 0 and base_rate > settings.executor_max_price:
            continue
        # Verified only
        if settings.executor_verified_only and not profile.get("is_verified", False):
            continue
        # Mandatory Stripe Identity — never show clients a provider whose identity is unverified
        if settings.require_identity_verification and not executor.get("identity_verified", False):
            continue
        # Hide new taskers (0 tasks)
        if not settings.executor_show_new and tasks_done == 0:
            continue

        # ── Commission (Variant B: commission is % of client total) ──
        # client_rate = base_rate / (1 - commission/100); platform = client - base.
        if base_rate and 0 < commission_percent < 100:
            final_rate = round(base_rate / (1 - commission_percent / 100.0), 2)
        else:
            final_rate = base_rate

        executor["average_rating"] = rating
        executor["base_hourly_rate"] = base_rate
        executor["final_hourly_rate"] = final_rate
        executor["commission_percentage"] = commission_percent
        executor["minimum_hours"] = max(1.0, float(profile.get("minimum_hours") or 1.0))
        executor["work_photos_count"] = _photo_counts.get(executor.get("user_id"), 0)

        # Show CLIENTS/guests per-skill prices WITH commission; admins see raw.
        if not _is_admin_viewer:
            skills_list = profile.get("skills")
            if isinstance(skills_list, list):
                marked = []
                for sk in skills_list:
                    if isinstance(sk, dict) and sk.get("hourly_rate"):
                        c = await _skill_commission(sk.get("category_id"))
                        raw = float(sk["hourly_rate"])
                        sk = dict(sk)
                        sk["provider_hourly_rate"] = round(raw, 2)
                        sk["hourly_rate"] = round(raw / (1 - c / 100.0), 2) if c > 0 else round(raw, 2)
                    marked.append(sk)
                profile["skills"] = marked
                executor["profile"] = profile

        filtered.append(executor)

    # ── Experience-based ranking (per category) ───────────────────────
    # Score = worked hours in this category + review adjustment. New providers
    # (registered < 3 days) are boosted to the top so they can earn a rating.
    if category and filtered:
        pids = [e.get("user_id") for e in filtered if e.get("user_id")]
        hours_map, adj_map, bonus_map = await _compute_category_ranking(category, pids)
        for e in filtered:
            uid = e.get("user_id")
            ch = hours_map.get(uid, 0.0)
            bon = bonus_map.get(uid, 0.0)
            e["category_hours"] = ch
            e["category_bonus_hours"] = bon
            e["ranking_score"] = round(ch + adj_map.get(uid, 0.0) + bon, 2)
            e["is_new_boost"] = _is_new_provider_boosted(e.get("created_at"))

    # ── Sort ──────────────────────────────────────────────────────────
    sort = settings.executor_listing_sort
    if sort == "price_asc":
        filtered.sort(key=lambda x: x.get("final_hourly_rate") or 0)
    elif sort == "price_desc":
        filtered.sort(key=lambda x: -(x.get("final_hourly_rate") or 0))
    elif sort == "newest":
        filtered.sort(key=lambda x: str(x.get("created_at") or ""), reverse=True)
    elif sort == "oldest":
        filtered.sort(key=lambda x: str(x.get("created_at") or ""))
    elif category:
        # Experience ranking: boosted new providers first (newest of them on
        # top), then everyone else by ranking score (hours + review adjustment).
        boosted = [e for e in filtered if e.get("is_new_boost")]
        rest = [e for e in filtered if not e.get("is_new_boost")]
        boosted.sort(key=lambda x: str(x.get("created_at") or ""), reverse=True)
        rest.sort(key=lambda x: -(x.get("ranking_score") or 0))
        filtered = boosted + rest
        for i, e in enumerate(filtered):
            e["ranking_position"] = i + 1
    elif sort == "rating":
        filtered.sort(key=lambda x: -(x.get("average_rating") or 0))
    elif sort == "tasks":
        filtered.sort(key=lambda x: -(x.get("completed_tasks_count") or 0))
    else:  # recommended
        filtered.sort(key=lambda x: (
            -(x.get("average_rating") or 0) * 0.6 +
            -(min(x.get("completed_tasks_count") or 0, 500) / 500) * 0.4
        ))

    logger.info("by-service timing: total %.2fs (%s returned)", _time.monotonic() - _t0, len(filtered))
    return JSONResponse(content=clean_bson(filtered))


@api_router.get("/diag/search-timing")
async def diag_search_timing(category: str = "electrical"):
    """Timings/counts only (no personal data) for each step of the pro search."""
    out: Dict[str, Any] = {}

    async def step(name, coro):
        t = _time.monotonic()
        try:
            res = await asyncio.wait_for(coro, timeout=20)
            out[name] = {"sec": round(_time.monotonic() - t, 2), "n": (res[0]["b"] if isinstance(res, list) and res and isinstance(res[0], dict) and "b" in res[0] else len(res) if isinstance(res, list) else res)}
            return res
        except Exception as e:
            out[name] = {"sec": round(_time.monotonic() - t, 2), "error": type(e).__name__}
            return []

    users = await step("users", db.users.find(
        {"role": "provider", "is_blocked": False, "hidden_from_clients": {"$ne": True}, "search_paused": {"$ne": True}},
        {"_id": 0, "user_id": 1}).to_list(1000))
    uids = [u["user_id"] for u in users if u.get("user_id")]
    await step("profiles_light", db.executor_profiles.find({"user_id": {"$in": uids}}, _SEARCH_PROFILE_EXCLUDE).to_list(2000))
    t = _time.monotonic()
    rows = await db.executor_profiles.aggregate([
        {"$match": {"user_id": {"$in": uids}}},
        {"$project": {"kv": {"$objectToArray": "$$ROOT"}}}, {"$unwind": "$kv"},
        {"$group": {"_id": "$kv.k", "b": {"$sum": {"$bsonSize": {"$arrayToObject": [[{"k": "f", "v": "$kv.v"}]]}}}}},
        {"$sort": {"b": -1}}, {"$limit": 8}]).to_list(8)
    out["profile_field_bytes"] = {"sec": round(_time.monotonic() - t, 2), "n": {r["_id"]: r["b"] for r in rows}}
    await step("profiles_bytes", db.executor_profiles.aggregate([
        {"$match": {"user_id": {"$in": uids}}},
        {"$group": {"_id": None, "b": {"$sum": {"$bsonSize": "$$ROOT"}}}}]).to_list(1))
    await step("users_bytes", db.users.aggregate([
        {"$match": {"user_id": {"$in": uids}}},
        {"$group": {"_id": None, "b": {"$sum": {"$bsonSize": "$$ROOT"}}}}]).to_list(1))
    await step("reviews", db.reviews.aggregate([
        {"$match": {"provider_id": {"$in": uids}}}, {"$group": {"_id": "$provider_id", "n": {"$sum": 1}}}]).to_list(2000))
    await step("tasks_done", db.tasks.aggregate([
        {"$match": {"provider_id": {"$in": uids}, "status": "completed"}}, {"$group": {"_id": "$provider_id", "n": {"$sum": 1}}}]).to_list(2000))
    await step("slots", db.availability_slots.find({"user_id": {"$in": uids}, "is_active": True}, {"_id": 0, "user_id": 1}).to_list(20000))
    await step("ranking", _compute_category_ranking(category, uids))
    for name, coll in (("count_users", db.users), ("count_tasks", db.tasks), ("count_bookings", db.bookings),
                       ("count_reviews", db.reviews), ("count_slots", db.availability_slots), ("count_blog", db.blog_posts)):
        await step(name, coll.estimated_document_count())
    return out


# Availability Calendar Routes
@api_router.post("/availability")
async def create_availability_slot(slot_data: AvailabilitySlotCreate, current_user: User = Depends(get_current_user)):
    """Executor creates availability slot"""
    if current_user.role not in [UserRole.PROVIDER, UserRole.ADMIN]:
        raise HTTPException(status_code=403, detail="Only providers can create availability slots")

    # Validate day_of_week
    if slot_data.day_of_week < 0 or slot_data.day_of_week > 6:
        raise HTTPException(status_code=400, detail="day_of_week must be 0-6 (0=Monday, 6=Sunday)")

    # Validate time format
    try:
        datetime.strptime(slot_data.start_time, "%H:%M")
        datetime.strptime(slot_data.end_time, "%H:%M")
    except ValueError:
        raise HTTPException(status_code=400, detail="Time must be in HH:MM format")

    slot_id = f"slot_{uuid.uuid4().hex[:12]}"
    slot = AvailabilitySlot(
        slot_id=slot_id,
        user_id=current_user.user_id,
        **slot_data.dict()
    )

    await db.availability_slots.insert_one(slot.dict())
    return slot.dict()

@api_router.post("/availability/copy-week")
async def copy_availability_week(payload: Dict[str, Any] = Body(...), current_user: User = Depends(get_current_user)):
    """Copy all one-off (specific_date) slots from the week containing `from_date`
    to the following week (+7 days). Skips duplicates. Weekly-recurring slots are
    unaffected (they already repeat)."""
    if current_user.role not in [UserRole.PROVIDER, UserRole.ADMIN]:
        raise HTTPException(status_code=403, detail="Only providers can copy availability")
    from_date = (payload.get("from_date") or "")[:10]
    try:
        d = datetime.strptime(from_date, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(status_code=400, detail="from_date must be YYYY-MM-DD")
    week_start = d - timedelta(days=d.weekday())  # Monday
    week_end = week_start + timedelta(days=6)

    slots = await db.availability_slots.find(
        {"user_id": current_user.user_id, "specific_date": {"$ne": None}}, {"_id": 0}
    ).to_list(1000)
    copied = 0
    skipped = 0
    for s in slots:
        try:
            sd = datetime.strptime(str(s.get("specific_date"))[:10], "%Y-%m-%d").date()
        except (ValueError, TypeError):
            continue
        if not (week_start <= sd <= week_end):
            continue
        new_date = (sd + timedelta(days=7)).isoformat()
        exists = await db.availability_slots.find_one({
            "user_id": current_user.user_id, "specific_date": new_date,
            "start_time": s.get("start_time"), "end_time": s.get("end_time"),
        })
        if exists:
            skipped += 1
            continue
        clone = AvailabilitySlot(
            slot_id=f"slot_{uuid.uuid4().hex[:12]}",
            user_id=current_user.user_id,
            day_of_week=(sd + timedelta(days=7)).weekday(),
            specific_date=new_date,
            start_time=s.get("start_time"),
            end_time=s.get("end_time"),
            location=s.get("location"),
        )
        await db.availability_slots.insert_one(clone.dict())
        copied += 1
    return {"ok": True, "copied": copied, "skipped": skipped}


@api_router.get("/availability/{user_id}")
async def get_executor_availability(user_id: str):
    """Get executor's availability calendar"""
    slots = await db.availability_slots.find(
        {"user_id": user_id, "is_active": True},
        {"_id": 0}
    ).sort("day_of_week", 1).to_list(100)

    return {"user_id": user_id, "slots": slots}

@api_router.get("/availability")
async def get_my_availability(current_user: User = Depends(get_current_user)):
    """Get current user's availability slots"""
    slots = await db.availability_slots.find(
        {"user_id": current_user.user_id},
        {"_id": 0}
    ).sort("day_of_week", 1).to_list(100)

    return {"slots": slots}

@api_router.put("/availability/{slot_id}")
async def update_availability_slot(
    slot_id: str,
    slot_update: AvailabilitySlotUpdate,
    current_user: User = Depends(get_current_user)
):
    """Update availability slot (executor or admin)"""
    slot = await db.availability_slots.find_one({"slot_id": slot_id}, {"_id": 0})
    if not slot:
        raise HTTPException(status_code=404, detail="Slot not found")

    # Check access
    if current_user.role != UserRole.ADMIN and slot["user_id"] != current_user.user_id:
        raise HTTPException(status_code=403, detail="Access denied")

    update_dict = slot_update.dict(exclude_unset=True)
    if not update_dict:
        raise HTTPException(status_code=400, detail="No fields to update")

    # Validate day_of_week if provided
    if "day_of_week" in update_dict:
        if update_dict["day_of_week"] < 0 or update_dict["day_of_week"] > 6:
            raise HTTPException(status_code=400, detail="day_of_week must be 0-6")

    # Validate time format if provided
    if "start_time" in update_dict:
        try:
            datetime.strptime(update_dict["start_time"], "%H:%M")
        except ValueError:
            raise HTTPException(status_code=400, detail="start_time must be in HH:MM format")

    if "end_time" in update_dict:
        try:
            datetime.strptime(update_dict["end_time"], "%H:%M")
        except ValueError:
            raise HTTPException(status_code=400, detail="end_time must be in HH:MM format")

    update_dict["updated_at"] = datetime.now(timezone.utc)

    await db.availability_slots.update_one(
        {"slot_id": slot_id},
        {"$set": update_dict}
    )

    updated_slot = await db.availability_slots.find_one({"slot_id": slot_id}, {"_id": 0})
    return updated_slot

@api_router.delete("/availability/{slot_id}")
async def delete_availability_slot(slot_id: str, current_user: User = Depends(get_current_user)):
    """Delete availability slot (executor or admin)"""
    slot = await db.availability_slots.find_one({"slot_id": slot_id}, {"_id": 0})
    if not slot:
        raise HTTPException(status_code=404, detail="Slot not found")

    # Check access
    if current_user.role != UserRole.ADMIN and slot["user_id"] != current_user.user_id:
        raise HTTPException(status_code=403, detail="Access denied")

    await db.availability_slots.delete_one({"slot_id": slot_id})
    return {"message": "Slot deleted successfully"}

# Pricing Routes
@api_router.get("/pricing/{executor_id}")
async def get_executor_pricing(executor_id: str):
    """Get executor's final pricing with admin commission applied"""
    # Get executor profile
    profile = await db.executor_profiles.find_one({"user_id": executor_id}, {"_id": 0})
    if not profile or not profile.get("hourly_rate"):
        raise HTTPException(status_code=404, detail="Executor pricing not found")

    base_rate = profile["hourly_rate"]

    # Get settings
    settings_doc = await db.settings.find_one({"setting_id": "app_settings"}, {"_id": 0})
    if not settings_doc:
        # Return base rate if no settings
        return {
            "executor_id": executor_id,
            "base_rate": base_rate,
            "final_rate": base_rate,
            "commission_percentage": 0,
            "commission_applied": False
        }

    settings = Settings(**settings_doc)

    # Calculate final rate
    if settings.apply_admin_commission and settings.admin_commission_percentage > 0:
        commission_amount = base_rate * (settings.admin_commission_percentage / 100)
        final_rate = base_rate + commission_amount
    else:
        final_rate = base_rate

    return {
        "executor_id": executor_id,
        "base_rate": base_rate,
        "final_rate": round(final_rate, 2),
        "commission_percentage": settings.admin_commission_percentage,
        "commission_applied": settings.apply_admin_commission
    }

@api_router.get("/executors/available")
async def get_available_executors(
    day_of_week: Optional[int] = None,
    location: Optional[str] = None,
    min_rating: Optional[float] = None,
    request: Request = None,
    current_user: User = Depends(get_current_user)
):
    """Get available executors with filters (for clients)"""
    # Check if feature is enabled
    settings_doc = await db.settings.find_one({"setting_id": "app_settings"}, {"_id": 0})
    if settings_doc:
        settings = Settings(**settings_doc)
        if not settings.allow_client_executor_selection:
            raise HTTPException(
                status_code=403,
                detail="Client executor selection is disabled by admin"
            )

    # Build aggregation pipeline
    match_conditions = {"role": "provider", "is_blocked": False}

    pipeline = [
        {"$match": match_conditions},
        {"$lookup": {
            "from": "executor_profiles",
            "localField": "user_id",
            "foreignField": "user_id",
            "as": "profile"
        }},
        {"$lookup": {
            "from": "reviews",
            "localField": "user_id",
            "foreignField": "provider_id",
            "as": "reviews"
        }},
        {"$lookup": {
            "from": "availability_slots",
            "localField": "user_id",
            "foreignField": "user_id",
            "as": "availability"
        }},
        {"$addFields": {
            "profile": {"$arrayElemAt": ["$profile", 0]},
            "total_reviews": {"$size": "$reviews"},
            "average_rating": {
                "$cond": {
                    "if": {"$gt": [{"$size": "$reviews"}, 0]},
                    "then": {"$avg": "$reviews.rating"},
                    "else": 0
                }
            }
        }},
        {"$project": {
            "_id": 0,
            "password_hash": 0,
            "reviews": 0,
            "profile._id": 0,
            "profile.portfolio_photos": 0,
            "profile.skills.photos": 0,
            "profile.certifications": 0,
            "payment_methods": 0,
            "saved_addresses": 0,
            "availability._id": 0
        }},
        {"$addFields": {"picture": _light_picture_expr()}},
    ]

    executors = await db.users.aggregate(pipeline).to_list(1000)
    _resolve_avatar_urls(executors, request)

    # ── Client location for service-area matching ───────────────────────
    # Use the client's own saved coordinates. If the client hasn't set a
    # location, we DON'T fall back to the platform's default centre — instead
    # we show every pro who has configured a work zone (distance coverage is
    # then enforced at booking time). This keeps the "Pros" browse tab useful
    # for clients who haven't entered an address yet.
    client_lat = getattr(current_user, "latitude", None)
    client_lng = getattr(current_user, "longitude", None)
    # Only use city for coverage matching when we also have coordinates; a bare
    # city string shouldn't hide geo-configured pros on the browse tab.
    has_client_loc = client_lat is not None and client_lng is not None
    client_city = getattr(current_user, "city", None) if has_client_loc else None
    if not has_client_loc:
        client_lat = client_lng = None

    # Apply filters
    _today = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%d")
    filtered = []
    for executor in executors:
        # Only active, upcoming slots are useful to clients (keeps the payload small).
        executor["availability"] = [
            sl for sl in (executor.get("availability") or [])
            if sl.get("is_active", True) and (not sl.get("specific_date") or str(sl["specific_date"])[:10] >= _today)
        ]
        # Hide pros with no configured work zone. When the client has a known
        # location, also hide pros whose zone doesn't cover it.
        has_config, covers = _provider_service_match(executor, client_city, client_lat, client_lng)
        if not has_config or not covers:
            continue

        # Filter by rating
        if min_rating and executor.get("average_rating", 0) < min_rating:
            continue

        # Filter by availability
        if day_of_week is not None:
            available_slots = [
                slot for slot in executor.get("availability", [])
                if slot.get("day_of_week") == day_of_week and slot.get("is_active", False)
            ]
            if not available_slots:
                continue
            executor["available_slots"] = available_slots

        # Filter by location
        if location:
            available_slots = executor.get("availability", [])
            if location:
                location_match = any(
                    location.lower() in slot.get("location", "").lower()
                    for slot in available_slots
                )
                if not location_match:
                    continue

        # Add pricing info
        if executor.get("profile") and executor["profile"].get("hourly_rate"):
            base_rate = executor["profile"]["hourly_rate"]

            # Apply commission if enabled
            if settings_doc:
                settings = Settings(**settings_doc)
                if settings.apply_admin_commission and settings.admin_commission_percentage > 0:
                    commission = base_rate * (settings.admin_commission_percentage / 100)
                    final_rate = base_rate + commission
                else:
                    final_rate = base_rate
            else:
                final_rate = base_rate

            executor["pricing"] = {
                "hourly_rate": round(final_rate, 2),
                "original_rate": base_rate
            }

        # Round rating
        if executor.get("average_rating"):
            executor["average_rating"] = round(executor["average_rating"], 2)
        executor["is_inactive"] = bool(executor.get("search_paused"))

        filtered.append(executor)

    # Active pros first (by rating), inactive (paused) pros at the end.
    filtered.sort(key=lambda x: (x.get("is_inactive", False), -(x.get("average_rating") or 0)))

    return JSONResponse(content=clean_bson({"executors": filtered, "total": len(filtered)}))

# ==================== TASKER MATCHING & SCORING ALGORITHM ====================

def calculate_tasker_score(
    tasker: Dict[str, Any],
    client_lat: Optional[float] = None,
    client_lng: Optional[float] = None,
    category: Optional[str] = None,
    settings: Optional[Settings] = None
) -> float:
    """
    Calculate tasker score based on specification:
    - Relevance: 30% (skills match)
    - Distance: 15%
    - Availability: 20%
    - Rating: 10%
    - Review count: 5%
    - Response speed: 5%
    - Acceptance rate: 5%
    - Cancellation penalty: -5%
    - Price competitiveness: 5%
    - Verified badge: 5%
    """
    score = 0
    profile = tasker.get("profile", {}) or {}

    # Relevance (30%) - skills match
    if category:
        skills = profile.get("skills", [])
        if category in skills or any(category.lower() in s.lower() for s in skills):
            score += 30
        else:
            score += 15  # Partial match
    else:
        score += 30  # No category filter, full points

    # Distance (15%)
    if client_lat and client_lng:
        tasker_lat = tasker.get("latitude") or profile.get("latitude")
        tasker_lng = tasker.get("longitude") or profile.get("longitude")
        if tasker_lat and tasker_lng:
            # Simple distance calculation (Haversine would be better)
            import math
            lat_diff = abs(client_lat - tasker_lat)
            lng_diff = abs(client_lng - tasker_lng)
            approx_distance_km = math.sqrt(lat_diff**2 + lng_diff**2) * 111  # Rough km

            max_radius = settings.max_search_radius_km if settings else 100
            if approx_distance_km <= 5:
                score += 15
            elif approx_distance_km <= 15:
                score += 12
            elif approx_distance_km <= max_radius:
                score += 8
            else:
                score += 0
        else:
            score += 10  # No location data, partial points
    else:
        score += 15  # No client location, full points

    # Availability (20%)
    availability = tasker.get("availability", [])
    if availability and len(availability) > 0:
        active_slots = [s for s in availability if s.get("is_active", True)]
        if len(active_slots) >= 5:
            score += 20
        elif len(active_slots) >= 3:
            score += 15
        else:
            score += 10
    else:
        score += 10  # No availability set

    # Rating (10%)
    avg_rating = tasker.get("average_rating", 0)
    if avg_rating >= 4.8:
        score += 10
    elif avg_rating >= 4.5:
        score += 8
    elif avg_rating >= 4.0:
        score += 6
    elif avg_rating >= 3.5:
        score += 4
    else:
        score += 2

    # Review count (5%)
    review_count = tasker.get("total_reviews", 0)
    if review_count >= 50:
        score += 5
    elif review_count >= 20:
        score += 4
    elif review_count >= 10:
        score += 3
    elif review_count >= 5:
        score += 2
    else:
        score += 1

    # Response speed (5%)
    response_time = profile.get("response_time_minutes")
    if response_time:
        if response_time <= 15:
            score += 5
        elif response_time <= 30:
            score += 4
        elif response_time <= 60:
            score += 3
        else:
            score += 1
    else:
        score += 3  # Default

    # Acceptance rate (5%)
    acceptance_rate = profile.get("acceptance_rate", 100)
    if acceptance_rate >= 95:
        score += 5
    elif acceptance_rate >= 85:
        score += 4
    elif acceptance_rate >= 75:
        score += 3
    else:
        score += 1

    # Cancellation penalty (-5%)
    cancellation_count = profile.get("cancellation_count", 0)
    if cancellation_count == 0:
        pass  # No penalty
    elif cancellation_count <= 2:
        score -= 2
    elif cancellation_count <= 5:
        score -= 3
    else:
        score -= 5

    # Price competitiveness (5%) - lower hourly rate = better
    hourly_rate = profile.get("hourly_rate", 0)
    if hourly_rate:
        if hourly_rate <= 25:
            score += 5
        elif hourly_rate <= 40:
            score += 4
        elif hourly_rate <= 60:
            score += 3
        else:
            score += 1
    else:
        score += 3  # Default

    # Verified badge (5%)
    if profile.get("is_verified"):
        score += 5
    badges = profile.get("badges", [])
    if "verified" in badges or "top_rated" in badges or "elite" in badges:
        score += 2  # Bonus

    return max(0, min(100, score))  # Clamp between 0-100

@api_router.get("/taskers/search")
async def search_taskers(
    category: Optional[str] = None,
    city: Optional[str] = None,
    zip_code: Optional[str] = None,
    lat: Optional[float] = None,
    lng: Optional[float] = None,
    min_rating: Optional[float] = None,
    max_price: Optional[float] = None,
    verified_only: bool = False,
    available_day: Optional[int] = None,  # 0-6 for Monday-Sunday
    sort_by: str = "score",  # score, rating, price, distance
    limit: int = 20
):
    """Search for taskers with advanced matching algorithm"""
    settings = await get_settings()

    # Build base query
    match_conditions = {"role": "provider", "is_blocked": False}

    pipeline = [
        {"$match": match_conditions},
        {"$lookup": {
            "from": "executor_profiles",
            "localField": "user_id",
            "foreignField": "user_id",
            "as": "profile"
        }},
        {"$lookup": {
            "from": "reviews",
            "localField": "user_id",
            "foreignField": "provider_id",
            "as": "reviews"
        }},
        {"$lookup": {
            "from": "availability_slots",
            "localField": "user_id",
            "foreignField": "user_id",
            "as": "availability"
        }},
        {"$lookup": {
            "from": "tasker_badges",
            "localField": "user_id",
            "foreignField": "user_id",
            "as": "badges_data"
        }},
        {"$addFields": {
            "profile": {"$arrayElemAt": ["$profile", 0]},
            "total_reviews": {"$size": "$reviews"},
            "average_rating": {
                "$cond": {
                    "if": {"$gt": [{"$size": "$reviews"}, 0]},
                    "then": {"$avg": "$reviews.rating"},
                    "else": 0
                }
            }
        }},
        {"$project": {
            "_id": 0,
            "password_hash": 0,
            "plain_password": 0,
            "reviews": 0,
            "profile._id": 0,
            "availability._id": 0,
            "badges_data._id": 0
        }}
    ]

    taskers = await db.users.aggregate(pipeline).to_list(1000)

    # Filter and score
    results = []
    for tasker in taskers:
        profile = tasker.get("profile", {}) or {}

        # Filter by category — provider must have at least one skill in that category
        if category:
            user_skills = profile.get("skills") or []
            if not user_skills or not any(_skill_matches_category(s, category) for s in user_skills):
                continue

        # Filter by rating
        if min_rating and tasker.get("average_rating", 0) < min_rating:
            continue

        # Filter by price
        if max_price and profile.get("hourly_rate", 0) > max_price:
            continue

        # Filter by verification
        if verified_only and not profile.get("is_verified"):
            continue

        # Filter by city/zip
        if city:
            service_cities = profile.get("service_cities", [])
            service_zones = profile.get("service_zones", [])
            if city.lower() not in [c.lower() for c in service_cities + service_zones]:
                continue

        if zip_code:
            service_zips = profile.get("service_zip_codes", [])
            if zip_code not in service_zips:
                continue

        # Filter by availability
        if available_day is not None:
            availability = tasker.get("availability", [])
            has_slot = any(
                slot.get("day_of_week") == available_day and slot.get("is_active", True)
                for slot in availability
            )
            if not has_slot:
                continue

        # Calculate score
        tasker["match_score"] = calculate_tasker_score(
            tasker, lat, lng, category, settings
        )

        # Add badges
        badges = [b["badge_type"] for b in tasker.get("badges_data", []) if b.get("is_active")]
        tasker["badges"] = badges

        # Clean up
        tasker.pop("badges_data", None)

        # Round rating
        if tasker.get("average_rating"):
            tasker["average_rating"] = round(tasker["average_rating"], 2)

        results.append(tasker)

    # Sort
    if sort_by == "score":
        results.sort(key=lambda x: x.get("match_score", 0), reverse=True)
    elif sort_by == "rating":
        results.sort(key=lambda x: x.get("average_rating", 0), reverse=True)
    elif sort_by == "price":
        results.sort(key=lambda x: (x.get("profile") or {}).get("hourly_rate", 999))
    elif sort_by == "reviews":
        results.sort(key=lambda x: x.get("total_reviews", 0), reverse=True)

    # Prioritize verified if enabled
    if settings.priority_verified_taskers:
        verified = [t for t in results if (t.get("profile") or {}).get("is_verified")]
        not_verified = [t for t in results if not (t.get("profile") or {}).get("is_verified")]
        results = verified + not_verified

    # Limit
    results = results[:limit]

    return JSONResponse(content=clean_bson({
        "taskers": results,
        "total": len(results),
        "filters_applied": {
            "category": category,
            "city": city,
            "verified_only": verified_only,
            "min_rating": min_rating
        }
    }))

# Admin Routes
@api_router.get("/admin/dashboard")
async def get_dashboard(current_user: User = Depends(require_admin)):
    total_users = await db.users.count_documents({})
    total_bookings = await db.bookings.count_documents({})
    total_services = await db.services.count_documents({})
    # Count bookings that are in early stages (DRAFT, POSTED, OFFERING) as pending
    pending_bookings = await db.bookings.count_documents({
        "status": {"$in": [BookingStatus.DRAFT, BookingStatus.POSTED, BookingStatus.OFFERING]}
    })

    return {
        "total_users": total_users,
        "total_bookings": total_bookings,
        "total_services": total_services,
        "pending_bookings": pending_bookings
    }

@api_router.get("/admin/users")
async def get_all_users(role: Optional[UserRole] = None, current_user: User = Depends(require_admin)):
    query = {}
    if role:
        query["role"] = role

    users = await db.users.find(query, {"_id": 0, "password_hash": 0}).to_list(1000)
    return users

@api_router.get("/admin/email-recipients")
async def admin_email_recipients(current_user: User = Depends(require_admin)):
    """Lightweight user list for the admin email composer recipient picker."""
    docs = await db.users.find(
        {}, {"_id": 0, "user_id": 1, "name": 1, "email": 1, "role": 1}
    ).to_list(5000)
    clients = sum(1 for d in docs if d.get("role") == "client")
    providers = sum(1 for d in docs if d.get("role") == "provider")
    return {
        "users": [d for d in docs if d.get("email")],
        "counts": {"all": len(docs), "clients": clients, "providers": providers},
    }

@api_router.post("/admin/send-email")
async def admin_send_email(payload: Dict[str, Any] = Body(...), current_user: User = Depends(require_admin)):
    """Admin broadcast: send an email to a custom address, specific users, or a
    group (all / clients / providers). Sends in the background and records a
    campaign row that can be polled via GET /admin/email-campaigns."""
    subject = (payload.get("subject") or "").strip()
    body = (payload.get("body") or "").strip()
    recipient_type = (payload.get("recipient_type") or "").strip()
    if not subject or not body:
        raise HTTPException(status_code=422, detail="Subject and message are required")

    emails: List[str] = []
    if recipient_type == "custom":
        raw = payload.get("custom_emails") or payload.get("custom_email") or []
        if isinstance(raw, str):
            raw = re.split(r"[,\n;\s]+", raw)
        for e in raw:
            e = (e or "").strip().lower()
            if e and "@" in e and "." in e.split("@")[-1]:
                emails.append(e)
    elif recipient_type == "users":
        ids = payload.get("user_ids") or []
        if ids:
            docs = await db.users.find({"user_id": {"$in": ids}}, {"_id": 0, "email": 1}).to_list(5000)
            emails = [d["email"] for d in docs if d.get("email")]
    elif recipient_type == "group":
        group = (payload.get("group") or "all").strip()
        q: Dict[str, Any] = {}
        if group == "clients":
            q = {"role": "client"}
        elif group == "providers":
            q = {"role": "provider"}
        docs = await db.users.find(q, {"_id": 0, "email": 1}).to_list(20000)
        emails = [d["email"] for d in docs if d.get("email")]
    else:
        raise HTTPException(status_code=422, detail="Invalid recipient_type")

    # de-duplicate, keep order
    emails = list(dict.fromkeys([e.lower() for e in emails if e]))
    if not emails:
        raise HTTPException(status_code=422, detail="No valid recipients found")

    campaign_id = f"camp_{uuid.uuid4().hex[:12]}"
    campaign = {
        "campaign_id": campaign_id,
        "subject": subject,
        "body_preview": body[:200],
        "recipient_type": recipient_type,
        "group": payload.get("group") if recipient_type == "group" else None,
        "recipients_count": len(emails),
        "sent": 0,
        "failed": 0,
        "status": "sending",
        "created_by": current_user.user_id,
        "created_by_email": current_user.email,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.email_campaigns.insert_one({**campaign})
    asyncio.create_task(_run_email_campaign(campaign_id, emails, subject, body))
    return {"ok": True, "campaign_id": campaign_id, "recipients_count": len(emails)}

@api_router.get("/admin/email-campaigns")
async def admin_email_campaigns(current_user: User = Depends(require_admin)):
    """Recent broadcast history (newest first)."""
    docs = await db.email_campaigns.find({}, {"_id": 0}).sort("created_at", -1).to_list(50)
    return docs

@api_router.get("/admin/sms-recipients")
async def admin_sms_recipients(current_user: User = Depends(require_admin)):
    """Lightweight user list (with phone numbers) for the SMS composer picker."""
    docs = await db.users.find(
        {"phone": {"$nin": [None, ""]}},
        {"_id": 0, "user_id": 1, "name": 1, "phone": 1, "role": 1, "phone_verified": 1},
    ).to_list(20000)
    clients = sum(1 for d in docs if d.get("role") == "client")
    providers = sum(1 for d in docs if d.get("role") == "provider")
    return {
        "users": docs,
        "counts": {"all": len(docs), "clients": clients, "providers": providers},
    }


@api_router.post("/admin/send-sms")
async def admin_send_sms(payload: Dict[str, Any] = Body(...), current_user: User = Depends(require_admin)):
    """Admin SMS broadcast: send to custom numbers, specific users, or a group
    (all / clients / providers). Sends in the background; records an sms_campaigns row."""
    body = (payload.get("body") or "").strip()
    recipient_type = (payload.get("recipient_type") or "").strip()
    if not body:
        raise HTTPException(status_code=422, detail="Message text is required")

    phones: List[str] = []
    if recipient_type == "custom":
        raw = payload.get("custom_phones") or payload.get("custom_numbers") or []
        if isinstance(raw, str):
            raw = re.split(r"[,\n;]+", raw)
        for ph in raw:
            ph = (ph or "").strip()
            digits = re.sub(r"[^\d]", "", ph)
            if len(digits) >= 8:
                phones.append(ph if ph.startswith("+") else digits)
    elif recipient_type == "users":
        ids = payload.get("user_ids") or []
        if ids:
            docs = await db.users.find({"user_id": {"$in": ids}}, {"_id": 0, "phone": 1}).to_list(20000)
            phones = [d["phone"] for d in docs if d.get("phone")]
    elif recipient_type == "group":
        group = (payload.get("group") or "all").strip()
        q: Dict[str, Any] = {"phone": {"$nin": [None, ""]}}
        if group == "clients":
            q["role"] = "client"
        elif group == "providers":
            q["role"] = "provider"
        docs = await db.users.find(q, {"_id": 0, "phone": 1}).to_list(20000)
        phones = [d["phone"] for d in docs if d.get("phone")]
    else:
        raise HTTPException(status_code=422, detail="Invalid recipient_type")

    phones = list(dict.fromkeys([p for p in phones if p]))
    if not phones:
        raise HTTPException(status_code=422, detail="No valid recipients found")

    campaign_id = f"smsc_{uuid.uuid4().hex[:12]}"
    campaign = {
        "campaign_id": campaign_id,
        "body_preview": body[:200],
        "recipient_type": recipient_type,
        "group": payload.get("group") if recipient_type == "group" else None,
        "recipients_count": len(phones),
        "sent": 0,
        "failed": 0,
        "status": "sending",
        "created_by": current_user.user_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.sms_campaigns.insert_one({**campaign})
    asyncio.create_task(_run_sms_campaign(campaign_id, phones, body))
    return {"ok": True, "campaign_id": campaign_id, "recipients_count": len(phones)}


@api_router.get("/admin/sms-campaigns")
async def admin_sms_campaigns(current_user: User = Depends(require_admin)):
    """Recent SMS broadcast history (newest first)."""
    docs = await db.sms_campaigns.find({}, {"_id": 0}).sort("created_at", -1).to_list(50)
    return docs



@api_router.put("/admin/users/{user_id}")
async def update_user_role(user_id: str, role: UserRole, current_user: User = Depends(require_admin)):
    result = await db.users.update_one(
        {"user_id": user_id},
        {"$set": {"role": role}}
    )

    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="User not found")

    updated_user = await db.users.find_one({"user_id": user_id}, {"_id": 0, "password_hash": 0})
    return updated_user

@api_router.post("/admin/users/{user_id}/block")
async def block_user(
    user_id: str,
    payload: Dict[str, Any] = Body(...),
    current_user: User = Depends(require_admin_or_moderator)
):
    """Block a user temporarily (with duration) or permanently (without duration)"""
    reason = (payload.get("reason") or "").strip()
    duration_hours = payload.get("duration_hours")
    if not reason:
        raise HTTPException(status_code=422, detail="A reason is required")
    if user_id == current_user.user_id:
        raise HTTPException(status_code=400, detail="Cannot block yourself")

    # Check if user exists
    user_doc = await db.users.find_one({"user_id": user_id}, {"_id": 0})
    if not user_doc:
        raise HTTPException(status_code=404, detail="User not found")

    update_data = {
        "is_blocked": True,
        "blocked_reason": reason,
        "blocked_by": current_user.user_id
    }

    if duration_hours:
        blocked_until = datetime.now(timezone.utc) + timedelta(hours=duration_hours)
        update_data["blocked_until"] = blocked_until
    else:
        update_data["blocked_until"] = None  # Permanent block

    await db.users.update_one(
        {"user_id": user_id},
        {"$set": update_data}
    )

    # Delete all user sessions to force logout
    await db.user_sessions.delete_many({"user_id": user_id})

    block_type = f"temporarily for {duration_hours} hours" if duration_hours else "permanently"
    return {
        "message": f"User blocked {block_type}",
        "user_id": user_id,
        "blocked_until": update_data.get("blocked_until")
    }

@api_router.post("/admin/users/{user_id}/unblock")
async def unblock_user(user_id: str, current_user: User = Depends(require_admin_or_moderator)):
    """Unblock a user"""
    result = await db.users.update_one(
        {"user_id": user_id},
        {"$set": {
            "is_blocked": False,
            "blocked_until": None,
            "blocked_reason": None,
            "blocked_by": None
        }}
    )

    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="User not found")

    return {"message": "User unblocked successfully", "user_id": user_id}


@api_router.post("/admin/users/{user_id}/toggle-visibility")
async def toggle_executor_visibility(user_id: str, current_user: User = Depends(require_admin)):
    """Admin toggles executor visibility in client listing"""
    user = await db.users.find_one({"user_id": user_id}, {"_id": 0})
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if user.get("role") != "provider":
        raise HTTPException(status_code=400, detail="Only providers can have visibility toggled")

    new_hidden = not user.get("hidden_from_clients", False)
    await db.users.update_one(
        {"user_id": user_id},
        {"$set": {"hidden_from_clients": new_hidden}}
    )
    return {
        "user_id": user_id,
        "hidden_from_clients": new_hidden,
        "message": f"Executor {'hidden from' if new_hidden else 'visible to'} clients"
    }


@api_router.get("/admin/executors")
async def get_all_executors_admin(current_user: User = Depends(require_admin)):
    """Admin: get all providers with full details including hidden status"""
    pipeline = [
        {"$match": {"role": "provider"}},
        {"$lookup": {
            "from": "executor_profiles",
            "localField": "user_id",
            "foreignField": "user_id",
            "as": "profile"
        }},
        {"$lookup": {
            "from": "reviews",
            "localField": "user_id",
            "foreignField": "provider_id",
            "as": "reviews"
        }},
        {"$lookup": {
            "from": "tasks",
            "let": {"uid": "$user_id"},
            "pipeline": [{"$match": {"$expr": {"$and": [
                {"$eq": ["$provider_id", "$$uid"]},
                {"$eq": ["$status", "completed"]}
            ]}}}],
            "as": "completed_tasks"
        }},
        {"$addFields": {
            "profile": {"$arrayElemAt": ["$profile", 0]},
            "total_reviews": {"$size": "$reviews"},
            "average_rating": {
                "$cond": {
                    "if": {"$gt": [{"$size": "$reviews"}, 0]},
                    "then": {"$avg": "$reviews.rating"},
                    "else": 0
                }
            },
            "completed_tasks_count": {"$size": "$completed_tasks"}
        }},
        {"$project": {"_id": 0, "password_hash": 0, "reviews": 0, "completed_tasks": 0, "profile._id": 0, "availability_slots._id": 0}},
        {"$sort": {"created_at": -1}}
    ]
    result = await db.users.aggregate(pipeline).to_list(1000)
    for r in result:
        if r.get("average_rating"):
            r["average_rating"] = round(r["average_rating"], 2)
    return JSONResponse(content=clean_bson(result))


@api_router.get("/admin/coverage")
async def admin_coverage(category: Optional[str] = None, current_user: User = Depends(require_admin)):
    """Admin Coverage Map data: active providers (with a configured work zone)
    as circles, per-category counts, and per-city coverage levels (green/
    yellow/red) based on the configured service-area cities/zones."""
    pipeline = [
        {"$match": {"role": "provider", "is_blocked": {"$ne": True}}},
        {"$lookup": {"from": "executor_profiles", "localField": "user_id", "foreignField": "user_id", "as": "profile"}},
        {"$addFields": {"profile": {"$arrayElemAt": ["$profile", 0]}}},
        {"$project": {"_id": 0, "password_hash": 0, "profile._id": 0}},
    ]
    users = await db.users.aggregate(pipeline).to_list(2000)

    cat_docs = await db.categories.find({}, {"_id": 0, "category_id": 1, "name": 1}).to_list(200)
    cat_names = {c["category_id"]: c.get("name") for c in cat_docs if c.get("category_id")}

    def _pretty(cid: str) -> str:
        return cat_names.get(cid) or cid.replace("_", " ").title()

    def _provider_categories(profile: dict) -> set:
        cats = set()
        for sk in (profile.get("skills") or []):
            if isinstance(sk, dict):
                cid = (sk.get("category_id") or "").strip()
                if cid:
                    cats.add(cid)
                nm = (sk.get("name") or sk.get("label") or "").lower().strip()
                if nm in SKILL_TO_CATEGORIES:
                    cats.add(SKILL_TO_CATEGORIES[nm])
            else:
                nm = str(sk).lower().strip()
                if nm in SKILL_TO_CATEGORIES:
                    cats.add(SKILL_TO_CATEGORIES[nm])
        return cats

    all_active = []  # every active provider (for global category counts)
    for u in users:
        prof = u.get("profile") or {}
        lat = prof.get("latitude")
        lng = prof.get("longitude")
        radius = prof.get("service_radius_km") or 0
        if not (lat and lng and radius and float(radius) > 0):
            continue  # active = configured work zone only
        cats = _provider_categories(prof)
        all_active.append({
            "user_id": u.get("user_id"),
            "name": u.get("full_name") or u.get("name") or u.get("username") or "Pro",
            "lat": float(lat), "lng": float(lng), "radius_miles": float(radius),
            "categories": sorted(cats),
        })

    # Global per-category counts (independent of the current filter)
    cat_counts: Dict[str, int] = {}
    for p in all_active:
        for c in p["categories"]:
            cat_counts[c] = cat_counts.get(c, 0) + 1
    categories = sorted(
        [{"id": cid, "name": _pretty(cid), "count": n} for cid, n in cat_counts.items()],
        key=lambda x: (-x["count"], x["name"]),
    )

    # Providers shown on the map (apply category filter)
    providers = [p for p in all_active if (not category or category in p["categories"])]

    # Coverage points from the configured service area (zone centers + cities)
    sa = await _get_service_area()
    points = []
    seen = set()
    for c in (sa.get("centers") or []):
        if c.get("lat") is not None and c.get("lng") is not None:
            label = c.get("label") or "Zone"
            points.append({"label": label, "lat": float(c["lat"]), "lng": float(c["lng"])})
            seen.add(label.lower())
    for city in (sa.get("cities") or []):
        if not city or city.lower() in seen:
            continue
        glat, glng = await _geocode_place(city)
        if glat is not None:
            points.append({"label": city, "lat": float(glat), "lng": float(glng)})
            seen.add(city.lower())

    for pt in points:
        cnt = 0
        for pr in providers:
            try:
                if _haversine_miles(pt["lat"], pt["lng"], pr["lat"], pr["lng"]) <= pr["radius_miles"]:
                    cnt += 1
            except (TypeError, ValueError):
                pass
        pt["count"] = cnt
        pt["level"] = "green" if cnt >= 3 else ("yellow" if cnt >= 1 else "red")

    return JSONResponse(content=clean_bson({
        "providers": providers,
        "categories": categories,
        "coverage_points": points,
        "total_active": len(all_active),
        "total_shown": len(providers),
        "states": sa.get("states") or [],
        "filter_category": category,
    }))


@api_router.get("/admin/sms-consents")
async def admin_sms_consents(q: Optional[str] = None, limit: int = 100, current_user: User = Depends(require_admin)):
    """Audit log of SMS opt-in proofs. Optional `q` filters by phone or user email/name."""
    query: Dict[str, Any] = {}
    if q:
        rx = {"$regex": re.escape(q.strip()), "$options": "i"}
        matched_ids = []
        async for u in db.users.find({"$or": [{"email": rx}, {"full_name": rx}, {"name": rx}]}, {"_id": 0, "user_id": 1}):
            matched_ids.append(u["user_id"])
        query = {"$or": [{"phone": rx}] + ([{"user_id": {"$in": matched_ids}}] if matched_ids else [])}
    limit = max(1, min(int(limit or 100), 500))
    recs = await db.sms_consents.find(query, {"_id": 0}).sort("created_at", -1).to_list(limit)

    user_ids = list({r.get("user_id") for r in recs if r.get("user_id")})
    users = {}
    if user_ids:
        async for u in db.users.find({"user_id": {"$in": user_ids}}, {"_id": 0, "user_id": 1, "full_name": 1, "name": 1, "email": 1}):
            users[u["user_id"]] = u
    for r in recs:
        u = users.get(r.get("user_id")) or {}
        r["user_name"] = u.get("full_name") or u.get("name") or "—"
        r["user_email"] = u.get("email") or "—"

    total = await db.sms_consents.count_documents({})
    return JSONResponse(content=clean_bson({"consents": recs, "total": total, "shown": len(recs)}))


_COVERAGE_MAP_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1.0"/>
<title>Coverage Map</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css"/>
<style>
  * { margin: 0; padding: 0; box-sizing: border-box; }
  body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; background: #f9fafb; }
  #map { width: 100%; height: 100vh; position: absolute; top: 0; left: 0; }
  #legend {
    position: absolute; bottom: 14px; left: 14px; z-index: 1000;
    background: #fff; border-radius: 12px; padding: 10px 14px;
    box-shadow: 0 2px 12px rgba(0,0,0,0.16); font-size: 12px; color: #374151;
  }
  #legend .row { display: flex; align-items: center; gap: 8px; margin: 3px 0; }
  #legend .dot { width: 12px; height: 12px; border-radius: 50%; display: inline-block; border: 2px solid #fff; box-shadow: 0 0 0 1px rgba(0,0,0,0.1); }
  .cov-label {
    background: #fff; border-radius: 12px; padding: 2px 8px; font-size: 12px; font-weight: 800;
    box-shadow: 0 1px 6px rgba(0,0,0,0.2); white-space: nowrap; border: 2px solid;
  }
  .leaflet-control-attribution { font-size: 9px; }
</style>
</head>
<body>
<div id="map"></div>
<div id="legend">
  <div class="row"><span class="dot" style="background:#3b82f6;"></span> Pro work zone</div>
  <div class="row"><span class="dot" style="background:#16a34a;"></span> Covered (3+ pros)</div>
  <div class="row"><span class="dot" style="background:#f59e0b;"></span> Few pros (1-2)</div>
  <div class="row"><span class="dot" style="background:#dc2626;"></span> No pros (0)</div>
</div>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script>
  const MI_TO_M = 1609.34;
  const LEVEL_COLORS = { green: '#16a34a', yellow: '#f59e0b', red: '#dc2626' };
  const map = L.map('map', { zoomControl: true, attributionControl: true }).setView([41.8781, -87.6298], 7);
  L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 18 }).addTo(map);
  let layer = L.layerGroup().addTo(map);
  function render(data) {
    layer.clearLayers();
    const providers = data.providers || [];
    const points = data.coverage_points || [];
    const bounds = [];
    providers.forEach(function (p) {
      if (p.lat == null || p.lng == null) return;
      const c = L.circle([p.lat, p.lng], {
        radius: (p.radius_miles || 1) * MI_TO_M,
        color: '#2563eb', fillColor: '#3b82f6', fillOpacity: 0.14, weight: 2,
      }).addTo(layer);
      c.bindPopup('<b>' + (p.name || 'Pro') + '</b><br/>' + (p.categories || []).join(', ') + '<br/>' + (p.radius_miles || 0) + ' mi radius');
      L.circleMarker([p.lat, p.lng], { radius: 4, color: '#2563eb', fillColor: '#2563eb', fillOpacity: 1 }).addTo(layer);
      bounds.push([p.lat, p.lng]);
    });
    points.forEach(function (pt) {
      if (pt.lat == null || pt.lng == null) return;
      const color = LEVEL_COLORS[pt.level] || '#6b7280';
      const warn = pt.count === 0 ? ' \\u26A0\\uFE0F' : '';
      const icon = L.divIcon({
        className: '',
        html: '<div class="cov-label" style="color:' + color + ';border-color:' + color + ';">' + pt.label + ': ' + pt.count + warn + '</div>',
        iconSize: [null, null], iconAnchor: [0, 12],
      });
      L.marker([pt.lat, pt.lng], { icon: icon }).addTo(layer);
      bounds.push([pt.lat, pt.lng]);
    });
    if (bounds.length) {
      try { map.fitBounds(bounds, { padding: [40, 40], maxZoom: 11 }); } catch (e) {}
    }
  }
  window.addEventListener('message', function (event) {
    try {
      const d = typeof event.data === 'string' ? JSON.parse(event.data) : event.data;
      if (d && d.type === 'coverage') render(d);
    } catch (e) {}
  });
  function announceReady() {
    try { if (window.parent) window.parent.postMessage(JSON.stringify({ type: 'coverage-ready' }), '*'); } catch (e) {}
  }
  announceReady();
  setTimeout(announceReady, 400);
</script>
</body>
</html>"""


@api_router.get("/admin/coverage-map", response_class=HTMLResponse)
async def admin_coverage_map():
    """Serves the Leaflet coverage-map shell from the backend so it does not
    depend on the frontend static deploy. Data is pushed in via postMessage."""
    return HTMLResponse(content=_COVERAGE_MAP_HTML)


# Admin Settings Routes
@api_router.get("/admin/settings")
async def get_admin_settings(current_user: User = Depends(require_admin)):
    """Get app settings"""
    settings = await db.settings.find_one({"setting_id": "app_settings"}, {"_id": 0})
    if not settings:
        default_settings = Settings()
        await db.settings.insert_one(default_settings.dict())
        return default_settings.dict()
    return settings

@api_router.put("/admin/settings/features")
async def update_feature_settings(
    settings_update: SettingsUpdate,
    current_user: User = Depends(require_admin)
):
    """Admin updates feature toggles and commission settings"""
    update_dict = settings_update.dict(exclude_unset=True)

    if not update_dict:
        raise HTTPException(status_code=400, detail="No fields to update")

    # Validate commission percentage
    if settings_update.admin_commission_percentage is not None:
        if settings_update.admin_commission_percentage < 0 or settings_update.admin_commission_percentage > 100:
            raise HTTPException(
                status_code=400,
                detail="Commission percentage must be between 0 and 100"
            )

    update_dict["updated_at"] = datetime.now(timezone.utc)

    # Upsert settings
    await db.settings.update_one(
        {"setting_id": "app_settings"},
        {"$set": update_dict},
        upsert=True
    )

    updated_settings = await db.settings.find_one({"setting_id": "app_settings"}, {"_id": 0})
    return updated_settings

@api_router.get("/admin/availability/{user_id}")
async def admin_get_executor_availability(user_id: str, current_user: User = Depends(require_admin)):
    """Admin views executor's availability"""
    slots = await db.availability_slots.find(
        {"user_id": user_id},
        {"_id": 0}
    ).sort("day_of_week", 1).to_list(100)

    # Get executor info
    executor = await db.users.find_one({"user_id": user_id}, {"_id": 0, "password_hash": 0})

    return {
        "executor": executor,
        "slots": slots
    }



@api_router.delete("/admin/users/{user_id}")
async def delete_user(user_id: str, current_user: User = Depends(require_admin)):
    """Delete a user and all their data"""
    if user_id == current_user.user_id:
        raise HTTPException(status_code=400, detail="Cannot delete yourself")

    # Check if user exists
    user_doc = await db.users.find_one({"user_id": user_id}, {"_id": 0})
    if not user_doc:
        raise HTTPException(status_code=404, detail="User not found")

    # Delete user and all related data
    await db.users.delete_one({"user_id": user_id})
    await db.user_sessions.delete_many({"user_id": user_id})
    await db.bookings.delete_many({"$or": [{"client_id": user_id}, {"provider_id": user_id}]})
    await db.tasks.delete_many({"provider_id": user_id})
    await db.messages.delete_many({"$or": [{"from_user_id": user_id}, {"to_user_id": user_id}]})
    await db.reviews.delete_many({"$or": [{"client_id": user_id}, {"provider_id": user_id}]})

    return {
        "message": "User and all related data deleted successfully",
        "user_id": user_id,
        "deleted_user": user_doc["email"]
    }

@api_router.put("/admin/users/{user_id}/profile")
async def update_user_profile(
    user_id: str,
    name: Optional[str] = None,
    email: Optional[EmailStr] = None,
    phone: Optional[str] = None,
    role: Optional[UserRole] = None,
    current_user: User = Depends(require_admin)
):
    """Update user profile (admin can edit any field)"""
    update_data = {}
    if name:
        update_data["name"] = name
    if email:
        norm_email = str(email).strip().lower()
        # Uniqueness check (case-insensitive), excluding this user
        existing = await db.users.find_one({**_ci_email(norm_email), "user_id": {"$ne": user_id}})
        if existing:
            raise HTTPException(status_code=400, detail="Email already in use")
        update_data["email"] = norm_email
        # Corrected email must be re-verified by its owner
        update_data["email_verified"] = False
        update_data["email_verified_at"] = None
    if phone:
        update_data["phone"] = phone
    if role:
        update_data["role"] = role

    if not update_data:
        raise HTTPException(status_code=400, detail="No fields to update")

    result = await db.users.update_one(
        {"user_id": user_id},
        {"$set": update_data}
    )

    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="User not found")

    updated_user = await db.users.find_one({"user_id": user_id}, {"_id": 0, "password_hash": 0})
    return updated_user

# Settings Routes
@api_router.get("/settings")
async def get_app_settings(current_user: User = Depends(require_admin)):
    settings = await get_settings()
    # Don't expose full API keys, only show if they exist
    return {
        "stripe_configured": bool(settings.stripe_api_key),
        "telegram_configured": bool(settings.telegram_bot_token),
        "ai_enabled": settings.ai_enabled
    }

@api_router.get("/settings/public")
async def get_public_settings():
    """Get public settings for frontend (no auth required)"""
    settings = await get_settings()
    return {
        # Language settings
        "default_language": settings.default_language or "en",
        "available_languages": settings.available_languages or ["en", "es", "uk"],
        "enable_geolocation_language": settings.enable_geolocation_language or False,
        # Currency
        "currency": settings.currency or "USD",
        "currency_symbol": settings.currency_symbol or "$",
        # Payment methods
        "payment_methods": {
            "stripe": settings.payment_methods_enabled.get("stripe", False) if settings.payment_methods_enabled else False,
            "zelle": settings.payment_methods_enabled.get("zelle", False) if settings.payment_methods_enabled else False,
            "venmo": settings.payment_methods_enabled.get("venmo", False) if settings.payment_methods_enabled else False
        },
        "stripe_public_key": settings.stripe_public_key if settings.payment_methods_enabled and settings.payment_methods_enabled.get("stripe") else None,
        "zelle_instructions": settings.zelle_instructions if settings.payment_methods_enabled and settings.payment_methods_enabled.get("zelle") else None,
        "venmo_instructions": settings.venmo_instructions if settings.payment_methods_enabled and settings.payment_methods_enabled.get("venmo") else None,
        # Push notifications
        "push_notifications_enabled": settings.send_push_notifications or False
    }

@api_router.put("/settings")
async def update_app_settings(settings_data: SettingsUpdate, current_user: User = Depends(require_admin)):
    update_dict = settings_data.dict(exclude_unset=True)
    update_dict["updated_at"] = datetime.now(timezone.utc)

    await db.settings.update_one(
        {"setting_id": "app_settings"},
        {"$set": update_dict},
        upsert=True
    )

    return {"message": "Settings updated successfully"}

async def _get_stripe_secret_key() -> Optional[str]:
    """Resolve Stripe secret key from (1) admin Integration Keys, (2) legacy settings, (3) env."""
    keys = await _get_integration_keys()
    k = keys.get("stripe_secret_key")
    if k:
        return k
    try:
        st = await get_settings()
        if getattr(st, "stripe_api_key", None):
            return st.stripe_api_key
    except Exception:
        pass
    return os.environ.get("STRIPE_API_KEY") or os.environ.get("STRIPE_SECRET_KEY")


async def _stripe_init() -> bool:
    """Initialize the stripe SDK with the resolved secret key. Returns True on success."""
    import stripe as _stripe
    key = await _get_stripe_secret_key()
    if not key:
        return False
    _stripe.api_key = key
    return True


def _normalize_frontend_origin(request: Request) -> str:
    """Pick where to send the user after Stripe checkout. Prefer the Origin/Referer
    header from the calling browser (e.g. https://handycl.netlify.app) so we don't
    redirect to the Railway backend host."""
    origin = request.headers.get("origin") or ""
    if origin and origin.startswith("http"):
        return origin.rstrip("/")
    ref = request.headers.get("referer") or ""
    if ref.startswith("http"):
        # strip path
        from urllib.parse import urlparse
        u = urlparse(ref)
        return f"{u.scheme}://{u.netloc}"
    # last-resort fallback (will point to backend; rarely correct but better than nothing)
    return str(request.base_url).rstrip("/")


# ==================== STRIPE CONNECT EXPRESS ====================

@api_router.post("/tasker/stripe-connect/onboard")
async def stripe_connect_onboard(request: Request, current_user: User = Depends(get_current_user)):
    """Create (or reuse) a Stripe Express Connected Account for the executor and
    return a one-time Account Link URL to send them to Stripe-hosted onboarding."""
    if current_user.role not in [UserRole.PROVIDER, UserRole.ADMIN]:
        raise HTTPException(status_code=403, detail="Only providers can onboard")
    if not await _stripe_init():
        raise HTTPException(status_code=500, detail="Stripe is not configured — add a Secret Key in Admin → Integrations")
    import stripe as _stripe
    # Look up existing connected account
    user = await db.users.find_one({"user_id": current_user.user_id}, {"_id": 0, "stripe_account_id": 1, "email": 1, "country": 1})
    acct_id = (user or {}).get("stripe_account_id")
    try:
        if not acct_id:
            account = await asyncio.to_thread(
                _stripe.Account.create,
                type="express",
                country=(user or {}).get("country") or "US",
                email=(user or {}).get("email") or current_user.email,
                capabilities={"transfers": {"requested": True}, "card_payments": {"requested": True}},
                business_type="individual",
                metadata={"user_id": current_user.user_id, "platform": "handyhub"},
            )
            acct_id = account.id
            await db.users.update_one(
                {"user_id": current_user.user_id},
                {"$set": {"stripe_account_id": acct_id, "stripe_connect_status": "pending"}},
            )
        frontend = _normalize_frontend_origin(request)
        link = await asyncio.to_thread(
            _stripe.AccountLink.create,
            account=acct_id,
            refresh_url=f"{frontend}/payout-setup?stripe_refresh=1",
            return_url=f"{frontend}/payout-setup?stripe_return=1",
            type="account_onboarding",
        )
        return {"url": link.url, "account_id": acct_id}
    except Exception as e:
        logger.error("Stripe Connect onboard failed: %s", e)
        raise HTTPException(status_code=500, detail=f"Stripe error: {e}")


@api_router.get("/tasker/stripe-connect/status")
async def stripe_connect_status(current_user: User = Depends(get_current_user)):
    """Return the executor's Stripe Connect account status (charges_enabled, payouts_enabled)."""
    if current_user.role not in [UserRole.PROVIDER, UserRole.ADMIN]:
        raise HTTPException(status_code=403, detail="Only providers")
    user = await db.users.find_one({"user_id": current_user.user_id}, {"_id": 0, "stripe_account_id": 1})
    acct_id = (user or {}).get("stripe_account_id")
    if not acct_id:
        return {"connected": False, "charges_enabled": False, "payouts_enabled": False, "details_submitted": False}
    if not await _stripe_init():
        return {"connected": False, "error": "stripe_not_configured"}
    import stripe as _stripe
    try:
        acct = await asyncio.to_thread(_stripe.Account.retrieve, acct_id)
        status_doc = {
            "connected": True,
            "account_id": acct_id,
            "charges_enabled": bool(getattr(acct, "charges_enabled", False)),
            "payouts_enabled": bool(getattr(acct, "payouts_enabled", False)),
            "details_submitted": bool(getattr(acct, "details_submitted", False)),
            "requirements": (acct.requirements.to_dict() if getattr(acct, "requirements", None) else None),
        }
        # Sync our local mirror
        await db.users.update_one(
            {"user_id": current_user.user_id},
            {"$set": {
                "stripe_connect_status": "active" if status_doc["charges_enabled"] and status_doc["payouts_enabled"] else "pending",
                "stripe_charges_enabled": status_doc["charges_enabled"],
                "stripe_payouts_enabled": status_doc["payouts_enabled"],
            }},
        )
        return status_doc
    except Exception as e:
        logger.warning("Stripe status check failed: %s", e)
        return {"connected": False, "error": str(e)}


@api_router.post("/tasker/stripe-connect/dashboard-link")
async def stripe_connect_dashboard_link(current_user: User = Depends(get_current_user)):
    """Generate a one-time Stripe Express dashboard login link for the connected executor."""
    if current_user.role not in [UserRole.PROVIDER, UserRole.ADMIN]:
        raise HTTPException(status_code=403, detail="Only providers")
    user = await db.users.find_one({"user_id": current_user.user_id}, {"_id": 0, "stripe_account_id": 1})
    acct_id = (user or {}).get("stripe_account_id")
    if not acct_id:
        raise HTTPException(status_code=404, detail="Stripe Connect is not connected yet")
    if not await _stripe_init():
        raise HTTPException(status_code=500, detail="Stripe is not configured")
    import stripe as _stripe
    try:
        link = await asyncio.to_thread(_stripe.Account.create_login_link, acct_id)
        return {"url": link.url}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ==================== END STRIPE CONNECT ====================

# Payment Routes
@api_router.post("/payments/checkout")
async def create_checkout_session(
    request: Request,
    booking_id: Optional[str] = None,
    payload: Optional[Dict[str, Any]] = Body(default=None),
    current_user: User = Depends(get_current_user),
):
    """Create a Stripe Checkout session for the given booking.
    Accepts booking_id as a query param OR in JSON body {"booking_id": "..."}."""
    if payload and not booking_id:
        booking_id = payload.get("booking_id")
    if not booking_id:
        raise HTTPException(status_code=422, detail="booking_id is required")

    # Get booking
    booking = await db.bookings.find_one({"booking_id": booking_id}, {"_id": 0})
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")

    if booking["client_id"] != current_user.user_id:
        raise HTTPException(status_code=403, detail="Access denied")

    # Resolve Stripe secret key (Integration Keys -> legacy settings -> env)
    api_key = await _get_stripe_secret_key()
    if not api_key:
        raise HTTPException(status_code=500, detail="Stripe is not configured — add a Secret Key in Admin → Integrations")

    # Compute final amount client should pay (commission already snapshotted on booking).
    # If snapshot missing/zero — recompute from category commission rate.
    amount = booking.get("total_price") or booking.get("client_total") or 0
    platform_take = float(booking.get("platform_take") or 0)
    executor_take = float(booking.get("executor_take") or 0)
    if platform_take <= 0 or executor_take <= 0:
        executor_rate = (
            float(booking.get("executor_rate") or 0)
            or float(booking.get("provider_hourly_rate") or 0)
            or float(booking.get("estimated_price") or 0)
            or float(amount or 0)
        )
        category_id = booking.get("category")
        pricing = await compute_client_pricing(executor_rate, category_id)
        amount = pricing["client_total"]
        platform_take = pricing["platform_take"]
        executor_take = pricing["executor_take"]
        try:
            await db.bookings.update_one(
                {"booking_id": booking_id},
                {"$set": {
                    "total_price": amount,
                    "executor_rate": pricing["executor_rate"],
                    "commission_rate_snapshot": pricing["commission_rate"],
                    "commission_amount": pricing["commission_amount"],
                    "platform_take": platform_take,
                    "executor_take": executor_take,
                }}
            )
            await db.tasks.update_many(
                {"booking_id": booking_id},
                {"$set": {
                    "total_price": amount,
                    "executor_take": executor_take,
                    "platform_take": platform_take,
                    "commission_rate_snapshot": pricing["commission_rate"],
                }}
            )
        except Exception as _e:
            logging.warning(f"checkout: failed to backfill booking split: {_e}")

    if not amount or amount <= 0:
        raise HTTPException(status_code=400, detail="Invalid booking amount")

    # Default currency: USD. Override via integration_keys.stripe_currency (uah/eur/etc).
    keys = await _get_integration_keys()
    currency = (keys.get("stripe_currency") or "usd").lower()

    frontend_url = _normalize_frontend_origin(request)
    success_url = f"{frontend_url}/payment-success?session_id={{CHECKOUT_SESSION_ID}}"
    cancel_url = f"{frontend_url}/payment-cancelled"

    # Look up provider's Stripe Connect account (if any) to enable auto-split
    provider_id = booking.get("provider_id")
    provider_acct_id = None
    provider_charges_enabled = False
    if provider_id:
        prov = await db.users.find_one(
            {"user_id": provider_id},
            {"_id": 0, "stripe_account_id": 1, "stripe_charges_enabled": 1},
        ) or {}
        provider_acct_id = prov.get("stripe_account_id")
        provider_charges_enabled = bool(prov.get("stripe_charges_enabled"))

    # Use native stripe SDK so we can pass transfer_data / application_fee_amount / statement_descriptor
    import stripe as _stripe
    _stripe.api_key = api_key

    # Stripe amounts are in the smallest currency unit (cents)
    amount_cents = int(round(float(amount) * 100))
    app_fee_cents = int(round(platform_take * 100)) if platform_take > 0 else 0

    pi_data: Dict[str, Any] = {
        "metadata": {"booking_id": booking_id, "user_id": current_user.user_id, "platform": "handyhub"},
        # Statement descriptor on customer's bank statement — keeps Ono-Fix charges
        # distinct from any other site sharing the same Stripe account (e.g. finscan.store).
        "statement_descriptor_suffix": "HANDYHUB",
    }
    enable_split = bool(provider_acct_id and provider_charges_enabled and app_fee_cents > 0 and app_fee_cents < amount_cents)
    if enable_split:
        pi_data["application_fee_amount"] = app_fee_cents
        pi_data["transfer_data"] = {"destination": provider_acct_id}

    session_params: Dict[str, Any] = {
        "mode": "payment",
        "payment_method_types": ["card"],
        "line_items": [{
            "price_data": {
                "currency": currency,
                "product_data": {
                    "name": booking.get("title") or "Ono-Fix — task payment",
                    "description": (booking.get("description") or "")[:200] or "Ono-Fix task payment",
                },
                "unit_amount": amount_cents,
            },
            "quantity": 1,
        }],
        "success_url": success_url,
        "cancel_url": cancel_url,
        "metadata": {"booking_id": booking_id, "user_id": current_user.user_id, "platform": "handyhub"},
        "payment_intent_data": pi_data,
    }

    try:
        session = await asyncio.to_thread(_stripe.checkout.Session.create, **session_params)
    except Exception as e:
        logger.error("Stripe Checkout create failed: %s", e)
        raise HTTPException(status_code=500, detail=f"Stripe error: {e}")

    # Create payment transaction
    transaction_id = f"txn_{uuid.uuid4().hex[:12]}"
    transaction = PaymentTransaction(
        transaction_id=transaction_id,
        booking_id=booking_id,
        user_id=current_user.user_id,
        amount=float(amount),
        currency=currency,
        session_id=session.id,
        payment_status="pending",
        metadata={
            "booking_id": booking_id,
            "split_enabled": enable_split,
            "destination_account": provider_acct_id if enable_split else None,
            "application_fee_amount": app_fee_cents if enable_split else 0,
        }
    )

    await db.payment_transactions.insert_one(transaction.dict())

    # Update booking
    await db.bookings.update_one(
        {"booking_id": booking_id},
        {"$set": {"payment_session_id": session.id}}
    )

    return {"url": session.url, "session_id": session.id, "split_enabled": enable_split}

@api_router.get("/payments/status/{session_id}")
async def get_payment_status(session_id: str, current_user: User = Depends(get_current_user)):
    """Poll Stripe for the latest checkout session status and reflect it locally."""
    transaction = await db.payment_transactions.find_one({"session_id": session_id}, {"_id": 0})
    if not transaction:
        raise HTTPException(status_code=404, detail="Transaction not found")

    if not await _stripe_init():
        raise HTTPException(status_code=500, detail="Stripe not configured")
    import stripe as _stripe
    try:
        session = await asyncio.to_thread(_stripe.checkout.Session.retrieve, session_id)
    except Exception as e:
        logger.error("Stripe Session.retrieve failed: %s", e)
        raise HTTPException(status_code=500, detail=f"Stripe error: {e}")

    payment_status = session.get("payment_status") or "unpaid"
    amount_total = session.get("amount_total") or 0
    currency = session.get("currency") or transaction.get("currency", "usd")

    if transaction["payment_status"] != payment_status:
        await db.payment_transactions.update_one(
            {"session_id": session_id},
            {"$set": {"payment_status": payment_status, "updated_at": datetime.now(timezone.utc)}},
        )
        if payment_status == "paid" and transaction.get("booking_id"):
            await db.bookings.update_one(
                {"booking_id": transaction["booking_id"]},
                {"$set": {"payment_status": "paid", "paid_at": datetime.now(timezone.utc)}},
            )

    return {
        "payment_status": payment_status,
        "amount": amount_total / 100 if amount_total else 0,
        "currency": currency,
    }


async def _resolve_booking_commission(booking: Dict[str, Any]) -> float:
    """Return the platform commission (platform_take) for a booking, recomputing
    from the category rate if the snapshot is missing/zero. Commission is added
    ON TOP of the executor's price (the platform's cut the client pays us)."""
    platform_take = float(booking.get("platform_take") or 0)
    if platform_take > 0:
        return platform_take
    executor_rate = (
        float(booking.get("executor_rate") or 0)
        or float(booking.get("provider_hourly_rate") or 0)
        or float(booking.get("estimated_price") or 0)
        or float(booking.get("total_price") or 0)
    )
    pricing = await compute_client_pricing(executor_rate, booking.get("category"))
    return float(pricing["platform_take"])


@api_router.post("/payments/commission-wallet-intent")
async def create_commission_wallet_intent(
    payload: Dict[str, Any] = Body(default={}),
    current_user: User = Depends(get_current_user),
):
    """Create a Stripe PaymentIntent for the PLATFORM COMMISSION only (no Connect).
    Used by the inline Apple Pay / Google Pay (Payment Request Button) flow on web.
    The executor's portion is paid directly to the executor via manual methods."""
    booking_id = payload.get("booking_id")
    if not booking_id:
        raise HTTPException(status_code=422, detail="booking_id is required")
    booking = await db.bookings.find_one({"booking_id": booking_id}, {"_id": 0})
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    if booking["client_id"] != current_user.user_id:
        raise HTTPException(status_code=403, detail="Access denied")

    api_key = await _get_stripe_secret_key()
    if not api_key:
        raise HTTPException(status_code=500, detail="Stripe is not configured — add a Secret Key in Admin → Integrations")

    keys = await _get_integration_keys()
    publishable_key = keys.get("stripe_publishable_key")
    if not publishable_key:
        raise HTTPException(status_code=500, detail="Stripe Publishable Key is not set in Admin → Integrations")
    currency = (keys.get("stripe_currency") or "usd").lower()

    commission = await _resolve_booking_commission(booking)
    if not commission or commission <= 0:
        raise HTTPException(status_code=400, detail="Commission is zero — nothing to pay via Stripe")
    amount_cents = int(round(float(commission) * 100))

    import stripe as _stripe
    _stripe.api_key = api_key
    try:
        intent = await asyncio.to_thread(
            _stripe.PaymentIntent.create,
            amount=amount_cents,
            currency=currency,
            automatic_payment_methods={"enabled": True, "allow_redirects": "never"},
            description=f"Ono-Fix commission — {booking.get('title') or booking_id}",
            statement_descriptor_suffix="HANDYHUB",
            metadata={
                "booking_id": booking_id,
                "user_id": current_user.user_id,
                "kind": "platform_commission",
                "platform": "handyhub",
            },
        )
    except Exception as e:
        logger.error("Stripe PaymentIntent create failed: %s", e)
        raise HTTPException(status_code=500, detail=f"Stripe error: {e}")

    transaction_id = f"txn_{uuid.uuid4().hex[:12]}"
    await db.payment_transactions.insert_one(PaymentTransaction(
        transaction_id=transaction_id,
        booking_id=booking_id,
        user_id=current_user.user_id,
        amount=float(commission),
        currency=currency,
        session_id=intent.id,  # store the PaymentIntent id in session_id slot
        payment_status="pending",
        metadata={"kind": "platform_commission", "payment_intent_id": intent.id},
    ).dict())

    return {
        "client_secret": intent.client_secret,
        "publishable_key": publishable_key,
        "payment_intent_id": intent.id,
        "amount": float(commission),
        "currency": currency,
    }


@api_router.post("/payments/commission-wallet-confirm")
async def confirm_commission_wallet(
    payload: Dict[str, Any] = Body(...),
    current_user: User = Depends(get_current_user),
):
    """After the wallet confirms the PaymentIntent client-side, verify it server-side
    and mark the platform commission as paid on the booking."""
    pi_id = payload.get("payment_intent_id")
    if not pi_id:
        raise HTTPException(status_code=422, detail="payment_intent_id is required")

    api_key = await _get_stripe_secret_key()
    if not api_key:
        raise HTTPException(status_code=500, detail="Stripe is not configured")
    import stripe as _stripe
    _stripe.api_key = api_key
    try:
        intent = await asyncio.to_thread(_stripe.PaymentIntent.retrieve, pi_id)
    except Exception as e:
        logger.error("Stripe PaymentIntent.retrieve failed: %s", e)
        raise HTTPException(status_code=500, detail=f"Stripe error: {e}")

    status = intent.get("status")
    txn = await db.payment_transactions.find_one({"session_id": pi_id}, {"_id": 0})
    booking_id = (txn or {}).get("booking_id") or (intent.get("metadata") or {}).get("booking_id")

    if status == "succeeded":
        await db.payment_transactions.update_one(
            {"session_id": pi_id},
            {"$set": {"payment_status": "paid", "updated_at": datetime.now(timezone.utc)}},
        )
        if booking_id:
            await db.bookings.update_one(
                {"booking_id": booking_id},
                {"$set": {"commission_paid": True, "commission_paid_at": datetime.now(timezone.utc)}},
            )
    return {"status": status, "paid": status == "succeeded", "booking_id": booking_id}


# ==================== FINIX (US marketplace split payments) ====================

FINIX_VERSION = "2022-02-01"


def _finix_base_url(env: Optional[str]) -> str:
    return ("https://finix.live-payments-api.com"
            if (env or "sandbox").lower() == "live"
            else "https://finix.sandbox-payments-api.com")


async def _finix_cfg() -> Optional[Dict[str, Any]]:
    """Resolve Finix config from admin Integration Keys. None when disabled/unconfigured."""
    keys = await _get_integration_keys()
    if not keys.get("enable_finix"):
        return None
    username = keys.get("finix_api_username")
    password = keys.get("finix_api_password")
    app_id = keys.get("finix_application_id")
    platform_merchant = keys.get("finix_platform_merchant_id")
    if not (username and password and app_id and platform_merchant):
        return None
    env = (keys.get("finix_environment") or "sandbox").lower()
    return {
        "base_url": _finix_base_url(env),
        "env": env,
        "auth": (username, password),
        "app_id": app_id,
        "platform_merchant": platform_merchant,
        "platform_identity": keys.get("finix_platform_identity_id"),
    }


def _finix_headers() -> Dict[str, str]:
    return {"Finix-Version": FINIX_VERSION, "Content-Type": "application/json"}


def _finix_err(resp) -> str:
    try:
        errs = resp.json().get("_embedded", {}).get("errors", [])
        if errs:
            return "; ".join(e.get("message") or e.get("code") or "error" for e in errs)
    except Exception:
        pass
    return resp.text[:300]


async def _finix_refresh_merchant_state(cfg: Optional[Dict[str, Any]], user_id: str, merchant_id: str) -> Optional[str]:
    """Fetch the live merchant onboarding state from Finix and persist it. Returns the state or None.
    Used to self-heal stale PROVISIONING states (sandbox approves a few seconds after onboarding)."""
    if not (cfg and merchant_id):
        return None
    import httpx
    try:
        async with httpx.AsyncClient(timeout=20.0, auth=cfg["auth"], headers=_finix_headers()) as http:
            r = await http.get(f"{cfg['base_url']}/merchants/{merchant_id}")
            if r.status_code < 400:
                state = r.json().get("onboarding_state")
                if state:
                    await db.users.update_one({"user_id": user_id}, {"$set": {"finix_onboarding_state": state}})
                return state
    except Exception:
        pass
    return None


@api_router.post("/payments/finix/onboard-executor")
async def finix_onboard_executor(
    payload: Dict[str, Any] = Body(default={}),
    current_user: User = Depends(get_current_user),
):
    """Onboard an executor as a Finix sub-merchant (Identity + bank + Merchant).
    Provider onboards self; admin may pass {"user_id": "..."}. In sandbox the merchant
    is auto-verified so it can immediately receive split funds."""
    cfg = await _finix_cfg()
    if not cfg:
        raise HTTPException(status_code=503, detail="Finix is not configured or is disabled")

    target_id = payload.get("user_id") if current_user.role == "admin" else current_user.user_id
    target = await db.users.find_one({"user_id": target_id}, {"_id": 0})
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    if target.get("finix_merchant_id"):
        return {"ok": True, "already_onboarded": True,
                "merchant_id": target["finix_merchant_id"],
                "onboarding_state": target.get("finix_onboarding_state")}

    full_name = (target.get("name") or "Tasker User").strip()
    parts = full_name.split(" ", 1)
    first_name = payload.get("first_name") or parts[0]
    last_name = payload.get("last_name") or (parts[1] if len(parts) > 1 else "Tasker")
    addr = payload.get("address") or {"line1": "741 Douglass St", "city": "San Mateo",
                                      "region": "CA", "postal_code": "94114", "country": "USA"}
    dob = payload.get("dob") or {"year": 1990, "month": 1, "day": 1}
    tax_id = payload.get("tax_id") or "123456789"
    # Bank account where the executor will receive payouts
    bank_account = payload.get("bank_account_number") or "123123123"
    bank_routing = payload.get("bank_routing_number") or "122105155"

    # Finix requires a valid US phone (e.g. 4156665555). Normalize the user's stored
    # phone (may be non-US, e.g. +380...) and fall back to a sandbox-valid number.
    _raw_phone = re.sub(r"\D", "", str(payload.get("phone") or target.get("phone") or ""))
    if len(_raw_phone) == 11 and _raw_phone.startswith("1"):
        _raw_phone = _raw_phone[1:]
    finix_phone = _raw_phone if len(_raw_phone) == 10 else "4155551234"

    identity_payload = {"entity": {
        "first_name": first_name, "last_name": last_name,
        "email": target.get("email"), "phone": finix_phone,
        "personal_address": addr, "dob": dob,
        "principal_percentage_ownership": 100, "title": "OWNER", "tax_id": tax_id,
        "business_name": payload.get("business_name") or f"{first_name} {last_name}",
        "business_type": payload.get("business_type") or "INDIVIDUAL_SOLE_PROPRIETORSHIP",
        "doing_business_as": payload.get("business_name") or f"{first_name} {last_name}",
        "business_phone": finix_phone,
        "business_tax_id": tax_id, "ownership_type": "PRIVATE",
        "business_address": addr, "url": "https://ono-fix.com",
        "incorporation_date": {"year": 2018, "month": 1, "day": 1},
        "default_statement_descriptor": (first_name + " " + last_name)[:20],
        "max_transaction_amount": 1000000, "mcc": "0742", "annual_card_volume": 1000000,
    }}

    import httpx
    async with httpx.AsyncClient(timeout=40.0, auth=cfg["auth"], headers=_finix_headers()) as http:
        r1 = await http.post(f"{cfg['base_url']}/identities", json=identity_payload)
        if r1.status_code >= 400:
            raise HTTPException(status_code=400, detail=f"Finix identity: {_finix_err(r1)}")
        identity_id = r1.json()["id"]

        r2 = await http.post(f"{cfg['base_url']}/payment_instruments", json={
            "type": "BANK_ACCOUNT", "identity": identity_id, "account_type": "CHECKING",
            "name": f"{first_name} {last_name}", "account_number": str(bank_account),
            "bank_code": str(bank_routing),
        })
        if r2.status_code >= 400:
            raise HTTPException(status_code=400, detail=f"Finix bank: {_finix_err(r2)}")
        bank_pi = r2.json()["id"]

        merchant_body: Dict[str, Any] = {}
        if cfg["env"] == "sandbox":
            merchant_body["processor"] = "DUMMY_V1"
        r3 = await http.post(f"{cfg['base_url']}/identities/{identity_id}/merchants", json=merchant_body)
        if r3.status_code >= 400:
            raise HTTPException(status_code=400, detail=f"Finix merchant: {_finix_err(r3)}")
        merchant = r3.json()
        merchant_id = merchant["id"]
        onboarding_state = merchant.get("onboarding_state")

        # Sandbox: force-approve so it can receive splits right away
        if cfg["env"] == "sandbox" and onboarding_state != "APPROVED":
            try:
                await http.post(f"{cfg['base_url']}/merchants/{merchant_id}/verifications",
                                json={"processor": "DUMMY_V1"})
            except Exception:
                pass
            m = await http.get(f"{cfg['base_url']}/merchants/{merchant_id}")
            if m.status_code < 400:
                onboarding_state = m.json().get("onboarding_state") or onboarding_state

    await db.users.update_one({"user_id": target_id}, {"$set": {
        "finix_identity_id": identity_id, "finix_merchant_id": merchant_id,
        "finix_bank_pi": bank_pi, "finix_onboarding_state": onboarding_state,
        "finix_onboarded_at": datetime.now(timezone.utc),
    }})
    return {"ok": True, "identity_id": identity_id, "merchant_id": merchant_id,
            "onboarding_state": onboarding_state}


@api_router.get("/payments/finix/executor-status")
async def finix_executor_status(current_user: User = Depends(get_current_user)):
    """Return the current executor's Finix onboarding state.
    If the stored state isn't APPROVED yet, refresh it live from Finix (sandbox
    auto-approves a few seconds after onboarding, so the saved state may be stale)."""
    u = await db.users.find_one({"user_id": current_user.user_id},
                                {"_id": 0, "finix_merchant_id": 1, "finix_onboarding_state": 1})
    merchant_id = (u or {}).get("finix_merchant_id")
    state = (u or {}).get("finix_onboarding_state")
    if merchant_id and state != "APPROVED":
        cfg = await _finix_cfg()
        fresh = await _finix_refresh_merchant_state(cfg, current_user.user_id, merchant_id)
        if fresh:
            state = fresh
    return {
        "onboarded": bool(merchant_id),
        "merchant_id": merchant_id,
        "onboarding_state": state,
    }


@api_router.post("/payments/finix/charge")
async def finix_charge(
    payload: Dict[str, Any] = Body(...),
    current_user: User = Depends(get_current_user),
):
    """Charge the client via Finix and split the funds: executor share -> executor's
    sub-merchant, commission -> platform. Amounts come from the booking's EXISTING
    split (no commission recomputation). `source` is a Finix payment-instrument token
    produced by Finix.js tokenization (card / Google Pay / Apple Pay) on the frontend."""
    cfg = await _finix_cfg()
    if not cfg:
        raise HTTPException(status_code=503, detail="Finix is not configured or is disabled")
    booking_id = payload.get("booking_id")
    source = payload.get("source")  # PIxxxx token
    if not booking_id or not source:
        raise HTTPException(status_code=422, detail="booking_id and source are required")

    booking = await db.bookings.find_one({"booking_id": booking_id}, {"_id": 0})
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    if booking["client_id"] != current_user.user_id:
        raise HTTPException(status_code=403, detail="Access denied")

    # Use the EXISTING computed split — do not recompute commission.
    platform_take = float(booking.get("platform_take") or 0)
    executor_take = float(booking.get("executor_take") or 0)
    # Hourly / at-completion bookings store the FINAL split on the TASK
    # (provider_payout = executor share, platform_fee = commission, final_price = client total),
    # computed when the pro completes the job. These are authoritative — prefer them.
    tk = await db.tasks.find_one(
        {"booking_id": booking_id},
        {"_id": 0, "provider_payout": 1, "platform_fee": 1, "final_price": 1})
    if tk and float(tk.get("final_price") or 0) > 0 and float(tk.get("provider_payout") or 0) > 0:
        executor_take = float(tk.get("provider_payout") or 0)
        platform_take = float(tk.get("platform_fee") or 0)
    if platform_take <= 0 or executor_take <= 0:
        raise HTTPException(status_code=400, detail="The split amount is not defined for this order")
    exec_cents = int(round(executor_take * 100))
    plat_cents = int(round(platform_take * 100))
    total_cents = exec_cents + plat_cents

    provider_id = booking.get("provider_id")
    prov = await db.users.find_one({"user_id": provider_id},
                                   {"_id": 0, "finix_merchant_id": 1, "finix_onboarding_state": 1}) if provider_id else None
    exec_merchant = (prov or {}).get("finix_merchant_id")
    if not exec_merchant:
        # Let the pro know they need to finish payout setup so this client can pay.
        if provider_id:
            asyncio.create_task(notify_user(
                provider_id, "payout_setup_required",
                "Action needed: connect your payouts",
                "A client is trying to pay you, but your Finix payout account isn't set up yet. "
                "Open Earnings → Where to receive funds → Connect Finix payouts to get paid.",
                related_id=booking.get("booking_id"), related_type="booking",
            ))
        raise HTTPException(status_code=409, detail="This pro hasn't set up payouts yet. We've let them know — please try again once they finish, or pay later.")
    prov_state = (prov or {}).get("finix_onboarding_state")
    if prov_state not in ("APPROVED", None):
        # State may be stale (sandbox approves a few seconds after onboarding) — refresh live.
        fresh = await _finix_refresh_merchant_state(cfg, provider_id, exec_merchant)
        if fresh:
            prov_state = fresh
        if prov_state not in ("APPROVED", None):
            if provider_id:
                asyncio.create_task(notify_user(
                    provider_id, "payout_setup_required",
                    "Your payout account is still being reviewed",
                    "A client is trying to pay you. Your Finix payout account isn't approved yet — "
                    "please check Earnings → Where to receive funds and complete any remaining steps.",
                    related_id=booking.get("booking_id"), related_type="booking",
                ))
            raise HTTPException(status_code=409, detail="This pro's payout account isn't active yet. We've notified them — please try again shortly.")

    keys = await _get_integration_keys()
    currency = "USD"  # Finix is US-only and processes USD regardless of platform display currency

    import httpx
    import traceback
    try:
        # If the frontend passed a Finix.js token (TKxxx), exchange it for a PaymentInstrument
        # linked to a buyer Identity (reused per client) before charging.
        if isinstance(source, str) and source.startswith("TK"):
            async with httpx.AsyncClient(timeout=40.0, auth=cfg["auth"], headers=_finix_headers()) as http:
                buyer = await db.users.find_one({"user_id": current_user.user_id},
                                                {"_id": 0, "finix_buyer_identity_id": 1, "name": 1, "email": 1})
                buyer_identity = (buyer or {}).get("finix_buyer_identity_id")
                if not buyer_identity:
                    nm = ((buyer or {}).get("name") or "Client User").split(" ", 1)
                    ri = await http.post(f"{cfg['base_url']}/identities", json={"entity": {
                        "first_name": nm[0], "last_name": nm[1] if len(nm) > 1 else "Client",
                        "email": (buyer or {}).get("email"),
                    }})
                    if ri.status_code >= 400:
                        raise HTTPException(status_code=400, detail=f"Finix buyer: {_finix_err(ri)}")
                    buyer_identity = ri.json()["id"]
                    await db.users.update_one({"user_id": current_user.user_id},
                                              {"$set": {"finix_buyer_identity_id": buyer_identity}})
                rpi = await http.post(f"{cfg['base_url']}/payment_instruments",
                                      json={"type": "TOKEN", "token": source, "identity": buyer_identity})
                if rpi.status_code >= 400:
                    raise HTTPException(status_code=400, detail=f"Finix card: {_finix_err(rpi)}")
                source = rpi.json()["id"]

        transfer_body = {
            "merchant": cfg["platform_merchant"], "currency": currency,
            "amount": total_cents, "source": source,
            "tags": {"booking_id": booking_id, "platform": "handyhub"},
            "split_transfers": [
                {"merchant": exec_merchant, "amount": exec_cents},
                {"merchant": cfg["platform_merchant"], "amount": plat_cents},
            ],
        }
        async with httpx.AsyncClient(timeout=40.0, auth=cfg["auth"], headers=_finix_headers()) as http:
            r = await http.post(f"{cfg['base_url']}/transfers", json=transfer_body)
        if r.status_code >= 400:
            logger.error("Finix transfer failed (%s): %s | body=%s", r.status_code, r.text[:600], transfer_body)
            raise HTTPException(status_code=400, detail=f"Finix: {_finix_err(r)}")
        tr = r.json()
        state = tr.get("state")
    except HTTPException:
        raise
    except Exception as ex:
        logger.error("Finix charge unexpected error: %s\n%s", ex, traceback.format_exc())
        raise HTTPException(status_code=502, detail=f"Finix payment failed: {str(ex)[:200]}")

    transaction_id = f"txn_{uuid.uuid4().hex[:12]}"
    await db.payment_transactions.insert_one(PaymentTransaction(
        transaction_id=transaction_id, booking_id=booking_id, user_id=current_user.user_id,
        amount=total_cents / 100.0, currency=currency.lower(), session_id=tr.get("id"),
        payment_status="paid" if state in ("SUCCEEDED", "PENDING") else "failed",
        metadata={"gateway": "finix", "transfer_id": tr.get("id"), "state": state,
                  "executor_merchant": exec_merchant, "executor_amount": exec_cents,
                  "platform_amount": plat_cents},
    ).dict())

    if state in ("SUCCEEDED", "PENDING"):
        now_paid = datetime.now(timezone.utc)
        await db.bookings.update_one({"booking_id": booking_id},
            {"$set": {"payment_status": "paid", "status": BookingStatus.PAID,
                      "paid_at": now_paid, "payment_gateway": "finix", "payment_method": "finix"}})
        # Mark the linked task PAID too, otherwise it keeps showing "Pay for task".
        await db.tasks.update_one({"booking_id": booking_id},
            {"$set": {"status": TaskStatus.PAID, "payment_status": "paid",
                      "paid_at": now_paid, "payment_method": "finix", "updated_at": now_paid}})
        # Loyalty: award points to the client for this paid order
        await _accrue_order_points(booking_id, total_cents / 100.0)
        # Notify all parties that payment arrived
        try:
            title = "Payment received"
            ttl = booking.get("title") or "task"
            await notify_user(current_user.user_id, "payment_received", title,
                              f"Your payment for \"{ttl}\" was successful (${total_cents/100:.2f}).",
                              related_id=booking_id, related_type="booking")
            if provider_id:
                await notify_user(provider_id, "payment_received", title,
                                  f"The client paid for \"{ttl}\". Your share of ${executor_take:.2f} will arrive in your account.",
                                  related_id=booking_id, related_type="booking")
            admins = await db.users.find({"role": "admin"}, {"_id": 0, "user_id": 1}).to_list(50)
            for a in admins:
                await notify_user(a["user_id"], "payment_received", title,
                                  f"New payment (Finix): \"{ttl}\" — ${total_cents/100:.2f} (commission ${platform_take:.2f}).",
                                  related_id=booking_id, related_type="booking", channels=["inapp", "push"])
        except Exception as e:
            logger.warning("payment notify failed: %s", e)

    return {"ok": True, "transfer_id": tr.get("id"), "state": state,
            "amount": total_cents / 100.0,
            "split": {"executor": executor_take, "platform": platform_take}}


@api_router.post("/webhook/finix")
async def finix_webhook(request: Request):
    """Best-effort Finix webhook: update transfer status & merchant onboarding state."""
    try:
        event = await request.json()
    except Exception:
        return {"received": True}
    etype = (event.get("type") or "").lower()
    entity = event.get("entity") or ""
    obj = (event.get("_embedded") or {})
    try:
        if "transfer" in etype:
            for t in obj.get("transfers", []):
                st = t.get("state")
                await db.payment_transactions.update_one(
                    {"session_id": t.get("id")},
                    {"$set": {"payment_status": "paid" if st == "SUCCEEDED" else st,
                              "updated_at": datetime.now(timezone.utc)}})
        elif "merchant" in etype or entity == "merchant":
            for m in obj.get("merchants", []):
                await db.users.update_one(
                    {"finix_merchant_id": m.get("id")},
                    {"$set": {"finix_onboarding_state": m.get("onboarding_state")}})
    except Exception as e:
        logger.warning("Finix webhook handling error: %s", e)
    return {"received": True}




# ── Stripe Identity (provider KYC / identity verification) ───────────────────
def _identity_return_url(request: Request) -> str:
    origin = _normalize_frontend_origin(request)
    return f"{origin.rstrip('/')}/identity-complete"


async def _apply_identity_verified(user_id: str, session_obj):
    """Mark a user's identity as verified from a Stripe verified session (webhook or poll)."""
    name = None
    try:
        vo = session_obj.get("verified_outputs") if isinstance(session_obj, dict) else getattr(session_obj, "verified_outputs", None)
        if vo:
            first = (vo.get("first_name") if isinstance(vo, dict) else getattr(vo, "first_name", None)) or ""
            last = (vo.get("last_name") if isinstance(vo, dict) else getattr(vo, "last_name", None)) or ""
            name = (str(first) + " " + str(last)).strip() or None
    except Exception:
        name = None
    await db.users.update_one({"user_id": user_id}, {"$set": {
        "identity_verified": True,
        "identity_status": "verified",
        "identity_verified_at": datetime.now(timezone.utc),
        "identity_verified_name": name,
        "identity_verified_method": "stripe",
        "identity_last_error": None,
    }})


@api_router.post("/identity/start")
async def identity_start(request: Request, current_user: User = Depends(get_current_user)):
    """Create (or resume) a Stripe Identity VerificationSession and return the hosted URL."""
    if current_user.role not in [UserRole.PROVIDER, UserRole.ADMIN]:
        raise HTTPException(status_code=403, detail="Only providers verify their identity")
    user = await db.users.find_one({"user_id": current_user.user_id}, {"_id": 0})
    if user and user.get("identity_verified"):
        return {"already_verified": True, "status": "verified"}
    if not await _stripe_init():
        raise HTTPException(status_code=500, detail="Stripe is not configured")
    import stripe as _stripe

    existing_id = (user or {}).get("stripe_verification_session_id")
    cur_status = (user or {}).get("identity_status")
    if existing_id and cur_status in ("processing", "requires_input", "unverified"):
        try:
            s = await asyncio.to_thread(_stripe.identity.VerificationSession.retrieve, existing_id)
            if s.status in ("requires_input", "processing") and getattr(s, "url", None):
                return {"url": s.url, "session_id": s.id, "status": s.status}
        except Exception:
            pass

    try:
        session = await asyncio.to_thread(
            _stripe.identity.VerificationSession.create,
            type="document",
            return_url=_identity_return_url(request),
            options={"document": {"require_matching_selfie": True}},
            metadata={"provider_id": current_user.user_id, "purpose": "provider_onboarding"},
        )
    except Exception as e:
        logger.error("Stripe Identity session create failed: %s", e)
        raise HTTPException(status_code=502, detail=f"Could not start verification: {e}")

    await db.users.update_one({"user_id": current_user.user_id}, {"$set": {
        "identity_status": session.status or "processing",
        "stripe_verification_session_id": session.id,
    }})
    return {"url": session.url, "session_id": session.id, "status": session.status}


@api_router.get("/identity/status")
async def identity_status_endpoint(current_user: User = Depends(get_current_user)):
    """Return the current user's identity verification status (refreshes from Stripe if pending)."""
    user = await db.users.find_one(
        {"user_id": current_user.user_id},
        {"_id": 0, "user_id": 1, "identity_verified": 1, "identity_status": 1, "identity_verified_at": 1,
         "identity_verified_name": 1, "identity_last_error": 1, "stripe_verification_session_id": 1},
    )
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    status = user.get("identity_status") or ("verified" if user.get("identity_verified") else "unverified")
    if not user.get("identity_verified") and user.get("stripe_verification_session_id") and status in ("processing", "requires_input", "unverified"):
        if await _stripe_init():
            import stripe as _stripe
            try:
                s = await asyncio.to_thread(_stripe.identity.VerificationSession.retrieve, user["stripe_verification_session_id"])
                if s.status == "verified":
                    await _apply_identity_verified(current_user.user_id, s)
                    status = "verified"
                    user["identity_verified"] = True
                else:
                    status = s.status or status
            except Exception:
                pass
    return {
        "identity_verified": bool(user.get("identity_verified")),
        "status": status,
        "verified_at": user.get("identity_verified_at"),
        "verified_name": user.get("identity_verified_name"),
        "last_error": user.get("identity_last_error"),
    }


@api_router.post("/admin/users/{user_id}/verify-identity")
async def admin_verify_identity(user_id: str, current_user: User = Depends(require_admin)):
    """Admin manual override — mark a provider's identity as verified without Stripe."""
    user = await db.users.find_one({"user_id": user_id}, {"_id": 0, "name": 1})
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    await db.users.update_one({"user_id": user_id}, {"$set": {
        "identity_verified": True,
        "identity_status": "verified",
        "identity_verified_at": datetime.now(timezone.utc),
        "identity_verified_name": user.get("name"),
        "identity_verified_method": "admin_manual",
        "identity_last_error": None,
    }})
    return {"ok": True, "identity_verified": True, "method": "admin_manual"}


@api_router.post("/admin/users/{user_id}/unverify-identity")
async def admin_unverify_identity(user_id: str, current_user: User = Depends(require_admin)):
    """Admin — revoke a provider's identity verification (e.g. suspected fraud)."""
    res = await db.users.update_one({"user_id": user_id}, {"$set": {
        "identity_verified": False,
        "identity_status": "unverified",
        "identity_verified_method": None,
    }})
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="User not found")
    return {"ok": True, "identity_verified": False}


@api_router.get("/provider/onboarding-status")
async def provider_onboarding_status(current_user: User = Depends(get_current_user)):
    """Checklist state for the provider onboarding guide. Each step is auto-detected from data."""
    if current_user.role not in [UserRole.PROVIDER, UserRole.ADMIN]:
        raise HTTPException(status_code=403, detail="Providers only")
    user = await db.users.find_one({"user_id": current_user.user_id}, {"_id": 0}) or {}
    profile = await db.executor_profiles.find_one({"user_id": current_user.user_id}, {"_id": 0}) or {}
    slots = await db.availability_slots.count_documents({"user_id": current_user.user_id})

    has_zone = bool(
        (profile.get("service_zones") or profile.get("service_cities"))
        or (profile.get("latitude") is not None and profile.get("longitude") is not None)
        or profile.get("service_radius_km")
    )
    steps = [
        {"key": "profile_photo", "done": bool(user.get("picture") or profile.get("photo") or profile.get("avatar"))},
        {"key": "work_zone", "done": has_zone},
        {"key": "skills", "done": len(profile.get("skills") or []) > 0},
        {"key": "availability", "done": slots > 0},
        {"key": "payout", "done": bool(user.get("zelle_handle") or user.get("venmo_handle") or user.get("paypal_email"))},
        {"key": "identity", "done": bool(user.get("identity_verified"))},
        {"key": "notifications", "done": bool(user.get("telegram_chat_id") or user.get("notification_prefs"))},
    ]
    completed = sum(1 for s in steps if s["done"])
    return {"steps": steps, "completed": completed, "total": len(steps), "complete": completed == len(steps)}


@api_router.get("/admin/users/{user_id}/client-detail")
async def admin_client_detail(user_id: str, current_user: User = Depends(require_admin)):
    """Admin: full client view — contact, location/addresses and the services they request."""
    user = await db.users.find_one({"user_id": user_id}, {"_id": 0, "password_hash": 0}) or None
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    tasks = await db.tasks.find({"client_id": user_id}, {"_id": 0}).sort("created_at", -1).to_list(25)

    def _iso(v):
        try:
            return v.isoformat() if hasattr(v, "isoformat") else v
        except Exception:
            return str(v)

    task_out = [{
        "task_id": t.get("task_id"),
        "title": t.get("title"),
        "category": t.get("category"),
        "address": t.get("address"),
        "status": t.get("status"),
        "final_price": t.get("final_price"),
        "scheduled_date": t.get("scheduled_date"),
        "created_at": _iso(t.get("created_at")),
    } for t in tasks]

    categories = sorted({(t.get("category") or "").strip() for t in tasks if t.get("category")})
    active = sum(1 for t in tasks if t.get("status") in ("open", "pending", "pending_acceptance", "accepted", "in_progress", "scheduled"))
    # Best-effort location: profile address, else newest task address, else a saved address
    location = user.get("address") or (task_out[0]["address"] if task_out else None)
    if not location and (user.get("saved_addresses") or []):
        location = (user["saved_addresses"][0] or {}).get("address")

    return {
        "user": {
            "user_id": user.get("user_id"),
            "name": user.get("name"),
            "email": user.get("email"),
            "phone": user.get("phone"),
            "address": user.get("address"),
            "latitude": user.get("latitude"),
            "longitude": user.get("longitude"),
            "saved_addresses": user.get("saved_addresses") or [],
            "created_at": _iso(user.get("created_at")),
            "is_blocked": user.get("is_blocked", False),
        },
        "location": location,
        "tasks": task_out,
        "stats": {
            "total_tasks": len(task_out),
            "active_tasks": active,
            "categories": categories,
        },
    }


def _public_base_url(request: Request) -> str:
    """Public origin of the backend, preferring proxy forwarded headers (Railway/ingress)."""
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme or "https"
    host = request.headers.get("x-forwarded-host") or request.headers.get("host")
    if host:
        return f"{proto}://{host}".rstrip("/")
    return str(request.base_url).rstrip("/")


def _html_to_text(raw: str) -> str:
    """Convert Soro's HTML article body into readable plain text (blog renders plain text)."""
    import re as _re
    import html as _html
    if not raw:
        return ""
    s = str(raw)
    s = _re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", "", s)
    s = _re.sub(r"(?i)<\s*br\s*/?>", "\n", s)
    s = _re.sub(r"(?i)</\s*(p|div|h[1-6]|li|ul|ol|section|article|table|tr)\s*>", "\n\n", s)
    s = _re.sub(r"(?i)<\s*li[^>]*>", "• ", s)
    s = _re.sub(r"(?s)<[^>]+>", "", s)  # strip remaining tags
    s = _html.unescape(s)
    s = _re.sub(r"[ \t]+", " ", s)
    s = _re.sub(r"\n[ \t]+", "\n", s)
    s = _re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


@api_router.post("/integrations/soro/publish")
async def soro_publish(request: Request, x_soro_token: Optional[str] = Header(None)):
    """Inbound webhook for Soro (trysoro.com). Soro POSTs a generated SEO article here on its
    schedule; we publish it to the Ono-Fix blog. Auth via a shared secret token."""
    settings = await get_settings()
    token = getattr(settings, "soro_webhook_token", None)
    if not token:
        raise HTTPException(status_code=403, detail="Soro integration is not configured. Generate a token in Admin → Integrations.")
    provided = x_soro_token or request.query_params.get("token") or request.headers.get("authorization", "").replace("Bearer ", "").strip()
    if provided != token:
        raise HTTPException(status_code=401, detail="Invalid Soro webhook token")
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON body")
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="Expected a JSON object")

    def pick(*keys):
        for k in keys:
            v = body.get(k)
            if v:
                return v
        return None

    title = pick("title", "headline", "name", "post_title") or "Untitled article"
    content_html = pick("content", "content_html", "html", "body", "body_html", "article", "description", "markdown", "post_content") or ""
    cover = pick("cover_image", "featured_image", "image", "image_url", "cover", "thumbnail", "hero_image")
    tags = body.get("tags") or body.get("keywords") or body.get("labels") or []
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(",") if t.strip()]
    category = pick("category", "topic", "niche")

    images = []
    if isinstance(cover, str) and cover.startswith("http"):
        images.append(cover)

    text = _html_to_text(content_html) if ("<" in str(content_html) and ">" in str(content_html)) else str(content_html)
    post = BlogPost(
        post_id=f"post_{uuid.uuid4().hex[:12]}",
        author_id="system_soro",
        author_role="admin",
        author_name="Ono-Fix",
        title=str(title)[:300],
        description=(text or str(title))[:20000],
        images=images,
        tags=[str(t)[:40] for t in tags][:20] if isinstance(tags, list) else [],
        category=(str(category)[:60] if category else None),
        is_published=True,
    )
    await db.blog_posts.insert_one(post.dict())
    logger.info("Soro published blog post %s: %s", post.post_id, post.title)
    return {"ok": True, "post_id": post.post_id, "url": f"/blog/{post.post_id}"}


@api_router.get("/admin/integrations/soro")
async def admin_get_soro(request: Request, current_user: User = Depends(require_admin)):
    """Admin: view the Soro webhook URL and current token status."""
    settings = await get_settings()
    token = getattr(settings, "soro_webhook_token", None)
    return {
        "configured": bool(token),
        "token": token,
        "webhook_url": f"{_public_base_url(request)}/api/integrations/soro/publish",
        "embed_url": getattr(settings, "soro_embed_url", None),
        "rss_url": getattr(settings, "soro_rss_url", None),
        "rss_last_sync": getattr(settings, "soro_rss_last_sync", None),
        "soro_posts_count": await db.blog_posts.count_documents({"source": "soro"}),
    }


@api_router.get("/integrations/soro/embed")
async def get_soro_embed():
    """Public: the Soro embed widget URL used by the on-site blog page."""
    settings = await get_settings()
    return {"embed_url": getattr(settings, "soro_embed_url", None)}


@api_router.put("/admin/integrations/soro/embed")
async def admin_set_soro_embed(request: Request, current_user: User = Depends(require_admin)):
    """Admin: save the Soro embed URL (or paste the full <script> — we extract the src)."""
    body = await request.json()
    raw = (body.get("embed_url") or "").strip()
    import re as _re
    m = _re.search(r'src="([^"]+)"', raw)
    if m:
        raw = m.group(1)
    await db.settings.update_one({"setting_id": "app_settings"}, {"$set": {"soro_embed_url": raw or None}}, upsert=True)
    return {"embed_url": raw or None}


@api_router.post("/admin/integrations/soro/token")
async def admin_rotate_soro_token(request: Request, current_user: User = Depends(require_admin)):
    """Admin: generate (or rotate) the Soro webhook secret token."""
    new_token = f"soro_{uuid.uuid4().hex}{uuid.uuid4().hex[:8]}"
    await db.settings.update_one({"setting_id": "app_settings"}, {"$set": {"soro_webhook_token": new_token}}, upsert=True)
    return {"token": new_token, "webhook_url": f"{_public_base_url(request)}/api/integrations/soro/publish"}


# ============================================================================
# SORO RSS → SERVER-RENDERED SEO BLOG (ono-fix.com/blog/...)
# The frontend is a Netlify SPA, so client-rendered blog pages aren't reliably
# crawled by Google. Instead we fetch Soro's RSS feed, store the articles, and
# serve real server-rendered HTML with full SEO meta tags. Netlify proxies
# /blog and /blog/* to these backend routes.
# ============================================================================

def _slugify(text: str) -> str:
    import re as _re
    s = (text or "").strip().lower()
    s = _re.sub(r"[^\w\s-]", "", s, flags=_re.UNICODE)
    s = _re.sub(r"[\s_-]+", "-", s).strip("-")
    return s[:80] or f"post-{uuid.uuid4().hex[:8]}"


def _sanitize_article_html(raw: str) -> str:
    """Keep readable formatting tags; strip scripts/styles/iframes and inline event handlers."""
    import re as _re
    if not raw:
        return ""
    s = str(raw)
    s = _re.sub(r"(?is)<(script|style|iframe|noscript|form|object|embed)[^>]*>.*?</\1>", "", s)
    s = _re.sub(r"(?is)<(script|style|iframe|noscript|form|object|embed)[^>]*/?>", "", s)
    s = _re.sub(r'(?i)\son\w+\s*=\s*"[^"]*"', "", s)
    s = _re.sub(r"(?i)\son\w+\s*=\s*'[^']*'", "", s)
    s = _re.sub(r"(?i)javascript:", "", s)
    return s.strip()


def _extract_cover_image(entry, content_html: str) -> Optional[str]:
    import re as _re
    # media:content / media:thumbnail
    try:
        for key in ("media_content", "media_thumbnail"):
            media = getattr(entry, key, None) or entry.get(key) if hasattr(entry, "get") else getattr(entry, key, None)
            if media and isinstance(media, list) and media:
                url = media[0].get("url")
                if url:
                    return url
    except Exception:
        pass
    # enclosure links
    try:
        for lnk in entry.get("links", []) if hasattr(entry, "get") else getattr(entry, "links", []):
            if lnk.get("rel") == "enclosure" and str(lnk.get("type", "")).startswith("image"):
                return lnk.get("href")
    except Exception:
        pass
    # first <img> in content
    m = _re.search(r'(?i)<img[^>]+src="([^"]+)"', content_html or "")
    if m:
        return m.group(1)
    return None


async def _soro_sync_rss(rss_url: Optional[str] = None) -> Dict[str, Any]:
    """Fetch Soro RSS and upsert articles into blog_posts. Returns a summary dict."""
    import feedparser
    if not rss_url:
        settings = await get_settings()
        rss_url = getattr(settings, "soro_rss_url", None)
    if not rss_url:
        return {"ok": False, "error": "No RSS URL configured", "imported": 0, "updated": 0}
    try:
        # Soro serves the feed via Vercel with a 1h cache — bust it so we always get the latest.
        import time as _time
        sep = "&" if "?" in rss_url else "?"
        fetch_url = f"{rss_url}{sep}nocache={int(_time.time())}"
        async with httpx.AsyncClient(timeout=25, follow_redirects=True) as client:
            resp = await client.get(fetch_url, headers={
                "User-Agent": "Ono-Fix-Blog/1.0",
                "Cache-Control": "no-cache",
                "Pragma": "no-cache",
            })
            resp.raise_for_status()
            raw_xml = resp.text
    except Exception as e:
        logger.warning("Soro RSS fetch failed: %s", e)
        return {"ok": False, "error": f"Fetch failed: {e}", "imported": 0, "updated": 0}

    feed = feedparser.parse(raw_xml)
    imported = 0
    updated = 0
    for entry in feed.entries:
        title = (entry.get("title") or "").strip() or "Untitled"
        link = (entry.get("link") or "").strip()
        guid = (entry.get("id") or entry.get("guid") or link or title).strip()
        # slug: prefer the last path segment of the article link so URLs match Soro's links
        slug = None
        if link:
            seg = link.rstrip("/").split("/")[-1]
            if seg and seg.lower() not in ("blog", "", "index"):
                slug = _slugify(seg)
        if not slug:
            slug = _slugify(title)

        content_html = ""
        if entry.get("content"):
            try:
                content_html = entry["content"][0].get("value", "")
            except Exception:
                content_html = ""
        if not content_html:
            content_html = entry.get("summary") or entry.get("description") or ""
        content_html = _sanitize_article_html(content_html)

        excerpt = _html_to_text(content_html)[:20000]
        cover = _extract_cover_image(entry, content_html)
        tags = []
        try:
            tags = [t.get("term") for t in entry.get("tags", []) if t.get("term")][:20]
        except Exception:
            tags = []

        created_at = datetime.now(timezone.utc)
        try:
            if entry.get("published_parsed"):
                import calendar as _cal
                created_at = datetime.fromtimestamp(_cal.timegm(entry["published_parsed"]), tz=timezone.utc)
        except Exception:
            pass

        set_fields = {
            "title": title[:300],
            "slug": slug,
            "content_html": content_html,
            "description": excerpt or title,
            "cover_image": cover,
            "images": [cover] if cover else [],
            "tags": tags,
            "source": "soro",
            "author_id": "system_soro",
            "author_role": "admin",
            "author_name": "Ono-Fix",
            "is_published": True,
            "updated_at": datetime.now(timezone.utc),
            "external_link": link or None,
        }
        existing = await db.blog_posts.find_one({"guid": guid}, {"_id": 0, "post_id": 1})
        if existing:
            await db.blog_posts.update_one({"guid": guid}, {"$set": set_fields})
            updated += 1
        else:
            await db.blog_posts.update_one(
                {"guid": guid},
                {"$set": set_fields, "$setOnInsert": {
                    "post_id": f"soro_{uuid.uuid4().hex[:12]}",
                    "guid": guid,
                    "created_at": created_at,
                    "likes_count": 0,
                    "comments_count": 0,
                    "is_pinned": False,
                }},
                upsert=True,
            )
            imported += 1

    now_iso = datetime.now(timezone.utc).isoformat()
    await db.settings.update_one({"setting_id": "app_settings"}, {"$set": {"soro_rss_last_sync": now_iso}}, upsert=True)
    logger.info("Soro RSS sync: %s imported, %s updated (feed items=%s)", imported, updated, len(feed.entries))
    return {"ok": True, "imported": imported, "updated": updated, "total_items": len(feed.entries), "last_sync": now_iso}


async def _soro_rss_loop():
    """Periodic Soro RSS sync (every 3 hours) when an RSS URL is configured."""
    await asyncio.sleep(20)  # let startup settle
    while True:
        try:
            settings = await get_settings()
            if getattr(settings, "soro_rss_url", None):
                await _soro_sync_rss()
        except Exception as e:
            logger.warning("Soro RSS loop error: %s", e)
        await asyncio.sleep(3 * 60 * 60)


@api_router.put("/admin/integrations/soro/rss")
async def admin_set_soro_rss(request: Request, current_user: User = Depends(require_admin)):
    """Admin: save the Soro RSS feed URL."""
    body = await request.json()
    url = (body.get("rss_url") or "").strip()
    await db.settings.update_one({"setting_id": "app_settings"}, {"$set": {"soro_rss_url": url or None}}, upsert=True)
    return {"rss_url": url or None}


@api_router.post("/admin/integrations/soro/sync-rss")
async def admin_sync_soro_rss(request: Request, current_user: User = Depends(require_admin)):
    """Admin: manually trigger a Soro RSS sync now."""
    body = {}
    try:
        body = await request.json()
    except Exception:
        pass
    url = (body.get("rss_url") or "").strip() or None
    if url:
        await db.settings.update_one({"setting_id": "app_settings"}, {"$set": {"soro_rss_url": url}}, upsert=True)
    result = await _soro_sync_rss(url)
    return result


def _render_blog_shell(title: str, description: str, canonical: str, body_html: str,
                       og_image: Optional[str] = None, article: bool = False,
                       published: Optional[str] = None,
                       ld_override: Optional[dict] = None,
                       noindex: bool = False,
                       extra_css: str = "") -> str:
    import html as _html
    t = _html.escape(title or "Ono-Fix Blog")
    d = _html.escape((description or "").replace("\n", " ").strip()[:300])
    og_img_tag = f'<meta property="og:image" content="{_html.escape(og_image)}"><meta name="twitter:image" content="{_html.escape(og_image)}">' if og_image else ""
    robots_tag = '<meta name="robots" content="noindex,follow">' if noindex else ""
    if ld_override is not None:
        ld = ld_override
    else:
        ld = {
            "@context": "https://schema.org",
            "@type": "Article" if article else "Blog",
            "headline": title,
            "description": (description or "")[:300],
            "url": canonical,
            "publisher": {"@type": "Organization", "name": "Ono-Fix", "url": "https://ono-fix.com"},
        }
        if og_image:
            ld["image"] = og_image
        if published:
            ld["datePublished"] = published
    import json as _json
    ld_json = _json.dumps(ld, ensure_ascii=False)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{t} | Ono-Fix</title>
<meta name="description" content="{d}">
<link rel="canonical" href="{_html.escape(canonical)}">
{robots_tag}
<meta property="og:type" content="{'article' if article else 'website'}">
<meta property="og:title" content="{t}">
<meta property="og:description" content="{d}">
<meta property="og:url" content="{_html.escape(canonical)}">
<meta property="og:site_name" content="Ono-Fix">
{og_img_tag}
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{t}">
<meta name="twitter:description" content="{d}">
<script type="application/ld+json">{ld_json}</script>
<style>
  :root{{--ink:#0f172a;--muted:#64748b;--line:#e2e8f0;--brand:#2563eb;--bg:#f8fafc}}
  *{{box-sizing:border-box}}
  body{{margin:0;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;color:var(--ink);background:var(--bg);line-height:1.7}}
  header.site{{background:#fff;border-bottom:1px solid var(--line);position:sticky;top:0;z-index:10}}
  header.site .wrap{{max-width:820px;margin:0 auto;padding:16px 20px;display:flex;align-items:center;justify-content:space-between}}
  .brand{{font-weight:800;font-size:20px;color:var(--ink);text-decoration:none;letter-spacing:-.02em}}
  .brand span{{color:var(--brand)}}
  .nav{{display:flex;gap:20px;margin-left:auto;margin-right:20px}}
  .nav a{{color:var(--ink);text-decoration:none;font-weight:600;font-size:15px}}
  .nav a:hover{{color:var(--brand)}}
  footer.site a{{color:var(--brand);text-decoration:none}}
  .cta{{background:var(--brand);color:#fff;text-decoration:none;padding:9px 16px;border-radius:999px;font-weight:600;font-size:14px}}
  main{{max-width:820px;margin:0 auto;padding:32px 20px 80px}}
  h1{{font-size:34px;line-height:1.2;letter-spacing:-.03em;margin:0 0 12px}}
  .meta{{color:var(--muted);font-size:14px;margin-bottom:24px}}
  .cover{{width:100%;border-radius:16px;margin:8px 0 28px;display:block}}
  article img{{max-width:100%;height:auto;border-radius:12px}}
  article h2{{font-size:24px;margin-top:36px;letter-spacing:-.02em}}
  article h3{{font-size:19px;margin-top:28px}}
  article p{{margin:16px 0}}
  article a{{color:var(--brand)}}
  .cta-block{{margin:48px 0 0;background:linear-gradient(135deg,#2563eb,#1d4ed8);border-radius:20px;padding:32px 28px;color:#fff;text-align:center}}
  .cta-block h3{{margin:0 0 8px;font-size:23px;letter-spacing:-.02em}}
  .cta-block p{{margin:0 0 20px;font-size:15px;color:#dbeafe;line-height:1.6}}
  .cta-btn{{display:inline-block;background:#fff;color:var(--brand);text-decoration:none;padding:13px 26px;border-radius:999px;font-weight:700;font-size:15px;transition:transform .15s ease}}
  .cta-btn:hover{{transform:translateY(-2px)}}
  .card{{background:#fff;border:1px solid var(--line);border-radius:16px;overflow:hidden;text-decoration:none;color:inherit;display:block;transition:transform .15s ease,box-shadow .15s ease}}
  .card:hover{{transform:translateY(-3px);box-shadow:0 12px 30px rgba(15,23,42,.08)}}
  .card .thumb{{width:100%;aspect-ratio:16/9;object-fit:cover;background:#e2e8f0;display:block}}
  .card .body{{padding:18px 20px}}
  .card h2{{font-size:19px;margin:0 0 8px;letter-spacing:-.01em}}
  .card p{{margin:0;color:var(--muted);font-size:14px}}
  .grid{{display:grid;grid-template-columns:1fr;gap:20px}}
  @media(min-width:640px){{.grid{{grid-template-columns:1fr 1fr}}}}
  .lead{{color:var(--muted);font-size:16px;margin:-8px 0 28px}}
  ol.steps{{padding-left:20px;margin:16px 0}} ol.steps li{{margin:10px 0}}
  ul.links{{padding-left:20px;margin:16px 0}} ul.links li{{margin:8px 0}} ul.links a{{color:var(--brand)}}
  footer.site{{border-top:1px solid var(--line);background:#fff;color:var(--muted);font-size:13px;text-align:center;padding:24px}}
  .empty{{text-align:center;color:var(--muted);padding:60px 20px}}
{extra_css}
</style>
<script async src="https://www.googletagmanager.com/gtag/js?id=G-HVVD9QVZ98"></script>
<script>window.dataLayer=window.dataLayer||[];function gtag(){{dataLayer.push(arguments);}}gtag('js',new Date());gtag('config','G-HVVD9QVZ98');</script>
</head>
<body>
<header class="site"><div class="wrap">
  <a class="brand" href="/">Ono<span>-Fix</span></a>
  <nav class="nav"><a href="/services">Services</a><a href="/taskers">Taskers</a><a href="/blog">Blog</a></nav>
  <a class="cta" href="/">Book a pro →</a>
</div></header>
<main>
{body_html}
</main>
<footer class="site">© Ono-Fix — <a href="/">Home</a> · <a href="/services">Services</a> · <a href="/taskers">Taskers</a> · <a href="/blog">Blog</a> · <a href="/terms">Terms</a> · <a href="/privacy">Privacy</a></footer>
</body>
</html>"""


@api_router.get("/blog-render")
async def blog_render_list():
    """Server-rendered blog index for SEO. Proxied by Netlify at /blog."""
    from fastapi.responses import HTMLResponse
    import html as _html
    posts = await db.blog_posts.find(
        {"is_published": True},
        {"_id": 0, "slug": 1, "post_id": 1, "title": 1, "description": 1, "cover_image": 1, "images": {"$slice": 1}},
    ).sort([("is_pinned", -1), ("created_at", -1)]).limit(60).to_list(60)

    if posts:
        cards = []
        for p in posts:
            slug = p.get("slug") or p.get("post_id")
            href = f"/blog/{_html.escape(str(slug))}"
            title = _html.escape(p.get("title") or "Untitled")
            excerpt = _html.escape((p.get("description") or "").replace("\n", " ").strip()[:160])
            cover = p.get("cover_image") or (p.get("images") or [None])[0]
            thumb = f'<img class="thumb" src="{_html.escape(cover)}" alt="{title}" loading="lazy">' if cover else '<div class="thumb"></div>'
            cards.append(
                f'<a class="card" href="{href}">{thumb}<div class="body"><h2>{title}</h2><p>{excerpt}</p></div></a>'
            )
        body = f'<h1>The Ono-Fix Blog</h1><p class="lead">Home tips, guides and trusted advice from local pros.</p><div class="grid">{"".join(cards)}</div>'
    else:
        body = '<h1>The Ono-Fix Blog</h1><div class="empty">No articles yet — check back soon.</div>'

    html_out = _render_blog_shell(
        title="The Ono-Fix Blog",
        description="Home tips, guides and trusted advice from local pros at Ono-Fix.",
        canonical="https://ono-fix.com/blog",
        body_html=body,
    )
    return HTMLResponse(content=html_out)


@api_router.get("/blog-render/{slug}")
async def blog_render_article(slug: str):
    """Server-rendered single article for SEO. Proxied by Netlify at /blog/{slug}."""
    from fastapi.responses import HTMLResponse
    import html as _html
    post = await db.blog_posts.find_one(
        {"$or": [{"slug": slug}, {"post_id": slug}], "is_published": True}, {"_id": 0}
    )
    if not post:
        body = '<div class="empty"><h1>Article not found</h1><p>This article may have been moved or removed.</p><p><a href="/blog">← Back to the blog</a></p></div>'
        return HTMLResponse(
            content=_render_blog_shell("Article not found", "", "https://ono-fix.com/blog", body),
            status_code=404,
        )

    slug_final = post.get("slug") or post.get("post_id")
    canonical = f"https://ono-fix.com/blog/{slug_final}"
    title = post.get("title") or "Untitled"
    cover = post.get("cover_image") or (post.get("images") or [None])[0]
    published = None
    try:
        ca = post.get("created_at")
        published = ca.isoformat() if hasattr(ca, "isoformat") else str(ca) if ca else None
    except Exception:
        published = None
    date_label = ""
    try:
        ca = post.get("created_at")
        if hasattr(ca, "strftime"):
            date_label = ca.strftime("%B %-d, %Y")
    except Exception:
        date_label = ""

    # Body: use sanitized Soro HTML if present, else convert plain description to paragraphs
    if post.get("content_html"):
        content = _sanitize_article_html(post["content_html"])
    else:
        paras = [p.strip() for p in (post.get("description") or "").split("\n") if p.strip()]
        content = "".join(f"<p>{_html.escape(p)}</p>" for p in paras)

    cover_tag = f'<img class="cover" src="{_html.escape(cover)}" alt="{_html.escape(title)}">' if cover else ""
    meta_line = f'<div class="meta">By {_html.escape(post.get("author_name") or "Ono-Fix")}{" · " + date_label if date_label else ""}</div>'
    cta_block = await _article_cta(post)
    body = f'<a href="/blog" style="color:#64748b;text-decoration:none;font-size:14px">← All articles</a><h1>{_html.escape(title)}</h1>{meta_line}{cover_tag}<article>{content}</article>{cta_block}{await _neighbor_articles(post)}'

    html_out = _render_blog_shell(
        title=title,
        description=(post.get("description") or ""),
        canonical=canonical,
        body_html=body,
        og_image=cover,
        article=True,
        published=published,
    )
    return HTMLResponse(content=html_out)


async def _neighbor_articles(post: dict) -> str:
    """3 newer + 3 older articles around this one, so every article gets internal links."""
    import html as _html
    ca = post.get("created_at")
    proj = {"_id": 0, "slug": 1, "post_id": 1, "title": 1}
    base_q = {"is_published": True, "post_id": {"$ne": post.get("post_id")}}
    try:
        newer = await db.blog_posts.find({**base_q, "created_at": {"$gt": ca}}, proj).sort("created_at", 1).limit(3).to_list(3)
        older = await db.blog_posts.find({**base_q, "created_at": {"$lt": ca}}, proj).sort("created_at", -1).limit(6 - len(newer)).to_list(6)
    except Exception:
        return ""
    items = "".join(
        f'<li><a href="/blog/{_html.escape(p.get("slug") or p.get("post_id"))}">{_html.escape(p.get("title") or "Article")}</a></li>'
        for p in newer[::-1] + older if (p.get("slug") or p.get("post_id"))
    )
    return f'<section style="margin-top:32px"><h2 style="font-size:20px">More articles</h2><ul>{items}</ul></section>' if items else ""


_ARTICLE_TOPICS = [
    (r"plumb|leak|drain|faucet|toilet|pipe|water|clog|sink|shower|sewer|garbage disposal", "home_improvements", "Plumbing", "a plumber"),
    (r"electric|outlet|breaker|wiring|light|flicker|ceiling fan|gfci|circuit|smoke detector", "home_improvements", "Electrical", "an electrician"),
    (r"furnace|heating|hvac|air condition|\bac\b|thermostat|heat pump|boiler", "home_improvements", "Appliance installation", "a heating & AC pro"),
    (r"paint", "home_improvements", "Painting", "a painter"),
    (r"drywall|wall crack|wall hole|hole in (the )?wall|ceiling crack", "home_improvements", "Drywall", "a drywall pro"),
    (r"\btile|tiling|grout", "home_improvements", "Tiling", "a tiling pro"),
    (r"floor", "home_improvements", "Flooring", "a flooring pro"),
    (r"appliance|dishwasher|washer|dryer|refrigerator|fridge|oven|stove", "home_improvements", "Appliance installation", "an appliance pro"),
    (r"\bdoor|hinge|cabinet", "home_improvements", "Door & furniture repair", "a handyman"),
    (r"assembl|ikea|tv mount|mount(ing)? (a )?tv|shelf|shelves|wardrobe|dresser", "assembly", None, "a furniture assembly pro"),
    (r"clean|mold|mildew", "cleaning", None, "a cleaning pro"),
    (r"moving (help|company|service|day|truck)|movers|move-out|relocat|junk removal|hauling|packing", "moving", None, "a moving helper"),
    (r"lawn|snow|garden|yard|fence|pressure wash|gutter|landscap", "outdoor", None, "an outdoor pro"),
    (r"computer|wi-?fi|router|network|smart tv|laptop|printer", "it_tech", None, "a tech pro"),
    (r"party|event|wedding|birthday", "events", None, "an event helper"),
]


async def _article_topic(post: dict):
    """(category_id, skill, 'a plumber', category doc) matched from the article's title/slug/tags."""
    text = " ".join([post.get("title") or "", post.get("slug") or "", " ".join(post.get("tags") or [])]).lower()
    cat_id, skill, who = "home_improvements", None, "a local pro"
    for pattern, cid, sk, label in _ARTICLE_TOPICS:
        if re.search(pattern, text):
            cat_id, skill, who = cid, sk, label
            break
    cat = await db.categories.find_one({"category_id": cat_id, "is_active": {"$ne": False}}, {"_id": 0})
    if not cat:
        return None, None, who, None
    return cat_id, skill, who, cat


async def _article_cta(post: dict) -> str:
    """Topic-matched 'find a pro' block at the end of an article."""
    import html as _html
    from urllib.parse import urlencode
    cat_id, skill, who, cat = await _article_topic(post)
    q = {"category": cat_id} if cat_id else {}
    if skill:
        q["skill"] = skill
    book_href = "/?" + urlencode(q) if q else "/"
    cat_name = (cat or {}).get("name") or "home"
    services_link = (
        f'<p style="margin-top:16px"><a href="/services/{_html.escape(_category_slug(cat))}">See all {_html.escape(cat_name)} services →</a></p>'
        if cat else '<p style="margin-top:16px"><a href="/blog">More home repair tips →</a></p>'
    )
    return (
        '<div class="cta-block">'
        f'<h3>Need {_html.escape(who)}?</h3>'
        f'<p>Book {_html.escape(who)} near you on Ono-Fix — describe the job or snap a photo and get matched with a trusted local pro in minutes.</p>'
        f'<a class="cta-btn" href="{_html.escape(book_href)}" rel="nofollow">Find {_html.escape(who)} →</a>'
        '</div>' + services_link
    )


def _category_slug(cat: dict) -> str:
    """Stable, SEO-friendly slug for a category (hyphenated name, fallback id)."""
    base = (cat.get("name") or cat.get("category_id") or "").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", base).strip("-")
    return slug or (cat.get("category_id") or "").lower()


async def _related_blog_cards(limit: int = 4) -> str:
    """Small list of recent published articles for internal linking."""
    import html as _html
    try:
        posts = await db.blog_posts.find(
            {"is_published": True}, {"_id": 0, "slug": 1, "post_id": 1, "title": 1}
        ).sort("created_at", -1).limit(limit).to_list(limit)
    except Exception:
        posts = []
    if not posts:
        return ""
    items = []
    for p in posts:
        s = p.get("slug") or p.get("post_id")
        if not s:
            continue
        items.append(
            f'<li><a href="/blog/{_html.escape(str(s))}">{_html.escape(p.get("title") or "Read more")}</a></li>'
        )
    if not items:
        return ""
    return f'<h2>Helpful reading</h2><ul class="links">{"".join(items)}</ul>'


@api_router.get("/services-render")
async def services_render_index():
    """Server-rendered services directory for SEO. Proxied by Netlify at /services."""
    from fastapi.responses import HTMLResponse
    import html as _html
    cats = await db.categories.find(
        {"is_active": True}, {"_id": 0, "image": 0}
    ).to_list(200)
    # Only top-level categories in the directory (skip sub-categories).
    top = [c for c in cats if not c.get("parent_id")]
    if not top:
        top = cats

    cards = []
    for c in sorted(top, key=lambda x: (x.get("name") or "").lower()):
        slug = _category_slug(c)
        if not slug:
            continue
        name = _html.escape(c.get("name") or slug.replace("-", " ").title())
        desc = _html.escape((c.get("description") or f"Book a trusted local pro for {c.get('name') or 'this service'}. Snap a photo and get matched in minutes.").strip()[:150])
        cards.append(
            f'<a class="card" href="/services/{_html.escape(slug)}"><div class="body"><h2>{name}</h2><p>{desc}</p></div></a>'
        )

    body = (
        '<h1>Home Services Near You</h1>'
        '<p class="lead">Browse every service Ono-Fix covers. Snap a photo of the problem and our AI matches you with the right trusted local pro in minutes.</p>'
        f'<div class="grid">{"".join(cards)}</div>'
    )
    ld = {
        "@context": "https://schema.org",
        "@type": "CollectionPage",
        "name": "Home Services — Ono-Fix",
        "url": "https://ono-fix.com/services",
        "description": "Browse every home service Ono-Fix covers across the United States.",
    }
    html_out = _render_blog_shell(
        title="Home Services Near You",
        description="Browse every home service Ono-Fix covers — plumbing, electrical, assembly, moving, cleaning and more. Snap a photo, get matched with a trusted local pro.",
        canonical="https://ono-fix.com/services",
        body_html=body,
        og_image="https://ono-fix.com/onofix-og-v2.png",
        ld_override=ld,
    )
    return HTMLResponse(content=html_out)


@api_router.get("/services-render/{slug}")
async def services_render_one(slug: str):
    """Server-rendered single service landing page for SEO. Proxied by Netlify at /services/{slug}."""
    from fastapi.responses import HTMLResponse
    import html as _html
    want = (slug or "").lower().strip()
    cats = await db.categories.find(
        {"is_active": True}, {"_id": 0, "image": 0}
    ).to_list(300)

    cat = None
    for c in cats:
        if _category_slug(c) == want or (c.get("category_id") or "").lower() == want:
            cat = c
            break

    if not cat:
        body = '<div class="empty"><h1>Service not found</h1><p>This service may have been moved or renamed.</p><p><a href="/services">← All services</a></p></div>'
        return HTMLResponse(
            content=_render_blog_shell("Service not found", "", "https://ono-fix.com/services", body),
            status_code=404,
        )

    name = cat.get("name") or want.replace("-", " ").title()
    final_slug = _category_slug(cat)
    canonical = f"https://ono-fix.com/services/{final_slug}"
    desc = (cat.get("description") or "").strip()
    meta_desc = desc or (
        f"Need {name.lower()} help? Snap a photo of the problem and Ono-Fix matches you with a trusted, "
        f"vetted local pro in minutes. Upfront pricing, no guesswork. Serving homes across the US."
    )

    # Sub-categories of this category (what's included).
    subs = [c for c in cats if (c.get("parent_id") == cat.get("category_id"))]
    if subs:
        sub_items = "".join(
            f'<li>{_html.escape(s.get("name") or "")}</li>'
            for s in sorted(subs, key=lambda x: (x.get("name") or "").lower()) if s.get("name")
        )
        included = f'<h2>What {_html.escape(name)} covers</h2><ul class="links">{sub_items}</ul>'
    else:
        included = ""

    intro = (
        f'<p>{_html.escape(desc)}</p>' if desc else
        f'<p>Looking for reliable <strong>{_html.escape(name.lower())}</strong> near you? '
        f'With Ono-Fix you simply snap a photo of the problem. Our AI identifies the issue and instantly '
        f'matches you with a trusted, background-checked local pro — with clear pricing before any work starts.</p>'
    )

    steps = (
        '<h2>How it works</h2>'
        '<ol class="steps">'
        '<li><strong>Snap a photo</strong> of the problem right from your phone.</li>'
        '<li><strong>Get matched</strong> — our AI identifies the issue and finds the right local pro.</li>'
        '<li><strong>Book &amp; relax</strong> — see upfront pricing, pick a time, and the pro arrives.</li>'
        '</ol>'
    )

    related = await _related_blog_cards(4)

    cta_block = (
        '<div class="cta-block">'
        f'<h3>Need {_html.escape(name.lower())} done?</h3>'
        '<p>Snap a photo of the problem and our AI matches you with a trusted local pro in minutes.</p>'
        '<a class="cta-btn" href="/">Order this service →</a>'
        '</div>'
    )

    body = (
        '<a href="/services" style="color:#64748b;text-decoration:none;font-size:14px">← All services</a>'
        f'<h1>{_html.escape(name)} Near You</h1>'
        f'{intro}{steps}{included}{related}{cta_block}'
    )

    ld = {
        "@context": "https://schema.org",
        "@type": "Service",
        "serviceType": name,
        "name": f"{name} — Ono-Fix",
        "description": meta_desc[:300],
        "url": canonical,
        "areaServed": {"@type": "Country", "name": "United States"},
        "provider": {"@type": "Organization", "name": "Ono-Fix", "url": "https://ono-fix.com"},
    }
    html_out = _render_blog_shell(
        title=f"{name} Near You",
        description=meta_desc,
        canonical=canonical,
        body_html=body,
        og_image="https://ono-fix.com/onofix-og-v2.png",
        ld_override=ld,
    )
    return HTMLResponse(content=html_out)



# ─── SEO: server-rendered tasker profile pages (/taskers, /taskers/<slug>) ───
# Public pages are generated on the server so Google can read them (the app
# itself is client-rendered). Netlify proxies /taskers and /taskers/* here.
# City is derived automatically from the pro's service cities, address,
# coverage coordinates or bio — no extra work for pros.

_SEO_CITIES = [
    ("Chicago", "IL", 41.8781, -87.6298),
    ("Niles", "IL", 42.0275, -87.8028),
    ("Skokie", "IL", 42.0324, -87.7416),
    ("Glenview", "IL", 42.0697, -87.7878),
    ("Morton Grove", "IL", 42.0406, -87.7828),
    ("Park Ridge", "IL", 42.0111, -87.8406),
    ("Des Plaines", "IL", 42.0334, -87.8834),
    ("Norridge", "IL", 41.9634, -87.8278),
    ("Harwood Heights", "IL", 41.9673, -87.8075),
    ("Evanston", "IL", 42.0451, -87.6877),
    ("Wilmette", "IL", 42.0723, -87.7228),
    ("Winnetka", "IL", 42.1081, -87.7359),
    ("Northbrook", "IL", 42.1275, -87.8289),
    ("Wheeling", "IL", 42.1392, -87.9289),
    ("Buffalo Grove", "IL", 42.1664, -87.9631),
    ("Arlington Heights", "IL", 42.0884, -87.9806),
    ("Mount Prospect", "IL", 42.0664, -87.9373),
    ("Prospect Heights", "IL", 42.0953, -87.9373),
    ("Palatine", "IL", 42.1103, -88.0342),
    ("Schaumburg", "IL", 42.0334, -88.0834),
    ("Elk Grove Village", "IL", 42.0039, -87.9703),
    ("Rosemont", "IL", 41.9953, -87.8734),
    ("Lincolnwood", "IL", 42.0045, -87.7381),
    ("Highland Park", "IL", 42.1817, -87.8003),
    ("Deerfield", "IL", 42.1711, -87.8445),
    ("Vernon Hills", "IL", 42.2195, -87.9795),
    ("Libertyville", "IL", 42.2831, -87.9531),
    ("Lake Forest", "IL", 42.2586, -87.8406),
    ("Waukegan", "IL", 42.3636, -87.8448),
    ("Oak Park", "IL", 41.8850, -87.7845),
    ("Cicero", "IL", 41.8456, -87.7539),
    ("Berwyn", "IL", 41.8506, -87.7937),
    ("Riverside", "IL", 41.8353, -87.8231),
    ("Brookfield", "IL", 41.8236, -87.8445),
    ("La Grange", "IL", 41.8050, -87.8695),
    ("Western Springs", "IL", 41.8095, -87.9006),
    ("Downers Grove", "IL", 41.8089, -88.0112),
    ("Westmont", "IL", 41.7959, -87.9759),
    ("Clarendon Hills", "IL", 41.7975, -87.9567),
    ("Darien", "IL", 41.7517, -87.9739),
    ("Willowbrook", "IL", 41.7698, -87.9359),
    ("Willow Springs", "IL", 41.7403, -87.8884),
    ("Justice", "IL", 41.7436, -87.8381),
    ("Bridgeview", "IL", 41.7500, -87.8042),
    ("Burbank", "IL", 41.7339, -87.7795),
    ("Oak Lawn", "IL", 41.7198, -87.7581),
    ("Evergreen Park", "IL", 41.7206, -87.7017),
    ("Alsip", "IL", 41.6689, -87.7387),
    ("Crestwood", "IL", 41.6448, -87.7417),
    ("Orland Park", "IL", 41.6303, -87.8539),
    ("Tinley Park", "IL", 41.5731, -87.7845),
    ("Frankfort", "IL", 41.4986, -87.8487),
    ("Mokena", "IL", 41.5261, -87.8895),
    ("Homer Glen", "IL", 41.6000, -87.9381),
    ("Lockport", "IL", 41.5895, -88.0578),
    ("Joliet", "IL", 41.5252, -88.0817),
    ("Bolingbrook", "IL", 41.6986, -88.0684),
    ("Naperville", "IL", 41.7508, -88.1535),
    ("Woodridge", "IL", 41.7469, -88.0503),
    ("Lisle", "IL", 41.8011, -88.0747),
    ("Wheaton", "IL", 41.8661, -88.1070),
    ("Glen Ellyn", "IL", 41.8775, -88.0670),
    ("Lombard", "IL", 41.8800, -88.0078),
    ("Villa Park", "IL", 41.8898, -87.9770),
    ("Elmhurst", "IL", 41.8995, -87.9403),
    ("Addison", "IL", 41.9317, -88.0026),
    ("Bensenville", "IL", 41.9550, -87.9401),
    ("Wood Dale", "IL", 41.9634, -87.9789),
    ("Itasca", "IL", 41.9750, -88.0073),
    ("Bloomingdale", "IL", 41.9575, -88.0809),
    ("Carol Stream", "IL", 41.9125, -88.1348),
    ("Glendale Heights", "IL", 41.9103, -88.0717),
    ("Hanover Park", "IL", 41.9995, -88.1451),
    ("Streamwood", "IL", 42.0256, -88.1784),
    ("Hoffman Estates", "IL", 42.0630, -88.1231),
    ("Bartlett", "IL", 41.9950, -88.1856),
    ("Elgin", "IL", 42.0354, -88.2826),
    ("Aurora", "IL", 41.7606, -88.3201),
    ("Northlake", "IL", 41.9173, -87.8956),
    ("Melrose Park", "IL", 41.9006, -87.8567),
    ("Bellwood", "IL", 41.8814, -87.8731),
    ("Maywood", "IL", 41.8792, -87.8431),
    ("Broadview", "IL", 41.8639, -87.8534),
    ("Hillside", "IL", 41.8775, -87.9028),
    ("Westchester", "IL", 41.8506, -87.8820),
    ("Hammond", "IN", 41.5834, -87.5000),
    ("Munster", "IN", 41.5645, -87.5125),
    ("Highland", "IN", 41.5536, -87.4520),
    ("Gary", "IN", 41.5934, -87.3464),
    ("Whiting", "IN", 41.6798, -87.4945),
    ("Kenosha", "WI", 42.5847, -87.8212),
]

# Handy aliases seen in free-text addresses.
_SEO_CITY_ALIASES = {
    "desplanes": ("Des Plaines", "IL"),
    "desplain": ("Des Plaines", "IL"),
    "chicagoland": ("Chicago", "IL"),
}

_SEO_CITY_PATTERNS = None


def _seo_city_patterns():
    """(regex, name, state) sorted longest-name-first, built once."""
    global _SEO_CITY_PATTERNS
    if _SEO_CITY_PATTERNS is None:
        pats = []
        for name, state, _lat, _lng in sorted(_SEO_CITIES, key=lambda c: -len(c[0])):
            words = [re.escape(w) for w in name.lower().split()]
            pats.append((re.compile(r"(?<![a-z])" + r"[\s\-]*".join(words) + r"(?![a-z])"), name, state))
        for alias, (name, state) in _SEO_CITY_ALIASES.items():
            pats.append((re.compile(r"(?<![a-z])" + re.escape(alias) + r"(?![a-z])"), name, state))
        _SEO_CITY_PATTERNS = pats
    return _SEO_CITY_PATTERNS


def _seo_find_city_in_text(text: Optional[str]):
    """Return (city, state) for the first known city mentioned in text."""
    if not text:
        return None, None
    low = str(text).lower()
    for pat, name, state in _seo_city_patterns():
        if pat.search(low):
            return name, state
    return None, None


def _seo_city_from_state_zip(text: Optional[str]):
    """Parse free-text addresses like '5211 n east river rd. Chicago il 60656'."""
    if not text:
        return None, None
    m = re.search(r"([A-Za-z][A-Za-z.'\- ]{1,60}?)[,\s]+(IL|IN|WI|Illinois|Indiana|Wisconsin)\b", str(text), flags=re.I)
    if not m:
        return None, None
    raw = m.group(1)
    part = raw.split(".")[-1].split(",")[-1].strip()
    words = [w for w in part.split() if w]
    if not words:
        return None, None
    city = " ".join(words[-2:]).title() if len(words) >= 2 and words[-1].lower() in ("heights", "park", "grove", "plaines", "forest", "lake", "village", "hills", "brook") else words[-1].title()
    if not re.fullmatch(r"[A-Za-z][A-Za-z .'\-]{1,30}", city):
        return None, None
    st = m.group(2).upper()
    state = {"ILLINOIS": "IL", "INDIANA": "IN", "WISCONSIN": "WI"}.get(st, st[:2].upper())
    return city, state


def _seo_distance_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    import math as _math
    r = 6371.0
    p1, p2 = _math.radians(lat1), _math.radians(lat2)
    dp, dl = _math.radians(lat2 - lat1), _math.radians(lng2 - lng1)
    a = _math.sin(dp / 2) ** 2 + _math.cos(p1) * _math.cos(p2) * _math.sin(dl / 2) ** 2
    return 2 * r * _math.asin(min(1.0, _math.sqrt(a)))


def _seo_city_from_coords(lat, lng):
    """Nearest known city to coverage coordinates (accepted within 25 km)."""
    try:
        lat, lng = float(lat), float(lng)
    except Exception:
        return None, None
    best, best_d = None, 9999.0
    for name, state, clat, clng in _SEO_CITIES:
        d = _seo_distance_km(lat, lng, clat, clng)
        if d < best_d:
            best, best_d = (name, state), d
    if best and best_d <= 25.0:
        return best
    return None, None


def _seo_tasker_city(user: dict, profile: dict):
    """City for a pro, derived automatically: service cities -> address ->
    coverage coordinates -> bio. May be approximate."""
    user = user or {}
    profile = profile or {}
    for key in ("service_cities", "service_zones"):
        for item in (profile.get(key) or []):
            if not isinstance(item, str) or not item.strip():
                continue
            c, s = _seo_find_city_in_text(item)
            if not c:
                c, s = _seo_city_from_state_zip(item)
            if c:
                return c, s
    addr = user.get("address") or profile.get("address") or ""
    for txt in (addr,):
        c, s = _seo_find_city_in_text(txt)
        if c:
            return c, s
        c, s = _seo_city_from_state_zip(txt)
        if c:
            return c, s
    lat = profile.get("latitude") or user.get("latitude")
    lng = profile.get("longitude") or user.get("longitude")
    c, s = _seo_city_from_coords(lat, lng)
    if c:
        return c, s
    return _seo_find_city_in_text(profile.get("bio") or "")


_SEO_SKILL_CATEGORIES_LOWER = {str(k).lower(): v for k, v in SKILL_TO_CATEGORIES.items()}

_SEO_CATEGORY_TITLES = {
    "electrical": "Electrician",
    "plumbing": "Plumber",
    "home_improvements": "Handyman",
    "assembly": "Furniture Assembly Pro",
    "cleaning": "Cleaning Pro",
    "moving": "Mover",
    "moving_delivery": "Mover",
    "outdoor": "Outdoor Pro",
    "outdoor_work": "Outdoor Pro",
    "personal": "Personal Assistant",
    "personal_assistance": "Personal Assistant",
    "it_tech": "IT & Tech Pro",
    "smart_home": "Smart Home Installer",
    "security_access": "Security Installer",
    "cat_0015474c": "Security Camera Installer",
    "networking": "Network Installer",
    "events": "Event Helper",
}

_SEO_TITLE_PRIORITY = [
    "electrical", "plumbing", "home_improvements", "assembly", "cleaning",
    "moving", "moving_delivery", "outdoor", "outdoor_work", "it_tech",
    "smart_home", "security_access", "cat_0015474c", "networking",
    "personal", "personal_assistance", "events",
]


def _seo_tasker_services(profile: dict):
    """[(service_name, category_id)] from profile skills (strings or dicts)."""
    out, seen = [], set()
    for raw in ((profile or {}).get("skills") or []):
        if isinstance(raw, dict):
            nm = " ".join(str(raw.get("name") or "").split())
            cat = str(raw.get("category_id") or "")
            if nm and not cat:
                cat = _SEO_SKILL_CATEGORIES_LOWER.get(nm.lower(), "")
        else:
            nm = " ".join(str(raw or "").split())
            cat = _SEO_SKILL_CATEGORIES_LOWER.get(nm.lower(), "")
        key = nm.lower()
        if nm and key not in seen:
            seen.add(key)
            out.append((nm[:80], cat))
    return out


def _seo_tasker_title(services, bio: str) -> str:
    """Job title from the pro's real skills only (no unverified qualifications)."""
    cats = [c for _, c in services if c]
    for c in _SEO_TITLE_PRIORITY:
        if c in cats:
            return _SEO_CATEGORY_TITLES.get(c, "Local Pro")
    text = (bio or "").lower()
    if "clean" in text:
        return "Cleaning Pro"
    if "moving" in text or "mover" in text:
        return "Mover"
    if "assembl" in text or "ikea" in text:
        return "Furniture Assembly Pro"
    if any(k in text for k in ("handyman", "repair", "paint", "drywall", "remodel")):
        return "Handyman"
    return "Home Service Pro"


def _seo_tasker_slug(name: str, user_id: str) -> str:
    """Readable + stable slug: name-slug + last 5 chars of the user id."""
    base = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")[:48] or "pro"
    tail = re.sub(r"[^a-z0-9]", "", str(user_id or "").split("_")[-1].lower())[-5:] or "pro"
    return f"{base}-{tail}"


def _seo_tasker_eligible(user: dict, profile: dict) -> bool:
    """Only real, active pros with some unique content get a public page."""
    if not user or user.get("role") != "provider":
        return False
    if user.get("is_blocked") or user.get("hidden_from_clients") or user.get("search_paused"):
        return False
    email = (user.get("email") or "").lower()
    name = (user.get("name") or "").strip().lower()
    if email.endswith("@test.com") or name.startswith("test"):
        return False
    p = profile or {}
    bio = (p.get("bio") or "").strip()
    if len(bio) >= 20:
        return True
    for s in (p.get("skills") or []):
        if isinstance(s, dict) and str(s.get("name") or "").strip():
            return True
        if isinstance(s, str) and s.strip():
            return True
    return False


_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

# Short, neutral descriptions of common service types (no claims about the pro).
_SEO_SERVICE_DESCRIPTIONS = [
    (("tv mount", "tv install", "tv wall"), "Wall-mounted TV installation, mounting brackets and cable management."),
    (("ikea",), "Assembly of IKEA furniture from flat-pack boxes to finished pieces."),
    (("office furniture",), "Assembly of desks, chairs and office furniture."),
    (("wardrobe", "closet"), "Wardrobe and closet assembly and installation."),
    (("shelf", "shelv"), "Shelf and wall fixture mounting."),
    (("furniture", "assembly"), "Assembly of beds, desks, wardrobes, cabinets and other furniture."),
    (("network", "router"), "Home network setup, router and Wi-Fi configuration."),
    (("ethernet", "lan ", "cabling", "cable"), "Ethernet and LAN cable installation."),
    (("wi-fi", "wifi", "access point"), "Wi-Fi installation and access point setup."),
    (("smart lock",), "Smart lock installation and setup."),
    (("video doorbell", "doorbell"), "Video doorbell installation and setup."),
    (("access control",), "Access control system installation."),
    (("intercom",), "Intercom system installation."),
    (("cctv", "security camera", "camera"), "CCTV and security camera installation."),
    (("security system", "alarm"), "Security system setup and troubleshooting."),
    (("smart home", "smart device"), "Smart home device installation and setup."),
    (("appliance",), "Appliance installation and hookup."),
    (("plumb", "faucet", "toilet"), "Faucet, toilet and small plumbing jobs."),
    (("electric", "outlet", "switch", "light"), "Electrical repairs, outlets, switches and light fixtures."),
    (("paint",), "Interior painting and touch-ups."),
    (("clean",), "Home and office cleaning."),
    (("moving", "mover", "delivery"), "Moving help and delivery of heavy items."),
    (("handyman", "repair", "maintenance", "odd job"), "Everyday home repairs and small fixes."),
]

_SEO_TECH_CATS = {"electrical", "networking", "smart_home", "security_access", "cat_0015474c", "it_tech"}

_SEO_PROFILE_CSS = """
  nav.tp-crumbs{font-size:14px;margin-bottom:14px}
  nav.tp-crumbs a{color:#64748b;text-decoration:none}
  nav.tp-crumbs span.sep{color:#94a3b8}
  .tp-hero{background:#fff;border:1px solid var(--line);border-radius:20px;padding:26px 24px;display:flex;gap:20px;align-items:flex-start;flex-wrap:wrap;margin-bottom:8px}
  .tp-avatar{width:92px;height:92px;border-radius:50%;object-fit:cover;flex:0 0 auto;background:#e2e8f0}
  .tp-avatar-ph{width:92px;height:92px;border-radius:50%;background:linear-gradient(135deg,#2563eb,#1d4ed8);color:#fff;display:flex;align-items:center;justify-content:center;font-size:34px;font-weight:800;flex:0 0 auto}
  .tp-hero-body{flex:1 1 260px;min-width:0}
  .tp-hero h1{font-size:29px;margin:0 0 8px}
  .tp-chips{display:flex;flex-wrap:wrap;gap:8px;margin:10px 0 16px;padding:0;list-style:none}
  .tp-chips li{background:#eff6ff;color:#1d4ed8;border-radius:999px;padding:4px 12px;font-size:13px;font-weight:600}
  .tp-hero .cta-btn{background:var(--brand);color:#fff}
  .tp-section h2{font-size:23px;margin-top:38px}
  .svc-grid{display:grid;grid-template-columns:1fr;gap:14px;margin:18px 0 8px}
  @media(min-width:640px){.svc-grid{grid-template-columns:1fr 1fr}}
  .svc-card{background:#fff;border:1px solid var(--line);border-radius:14px;padding:16px 18px;display:flex;flex-direction:column}
  .svc-card h3{font-size:17px;margin:0 0 6px}
  .svc-card p{font-size:14px;color:var(--muted);margin:0 0 12px;flex:1}
  .svc-btn{display:inline-block;font-size:13px;font-weight:700;color:var(--brand);text-decoration:none;border:1px solid #bfdbfe;background:#eff6ff;border-radius:999px;padding:6px 14px;align-self:flex-start}
  .svc-btn:hover{background:#dbeafe}
  .shots{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:12px;margin:16px 0}
  .shot{margin:0;background:#fff;border:1px solid var(--line);border-radius:12px;overflow:hidden}
  .shot img{width:100%;height:130px;object-fit:cover;display:block}
  .shot figcaption{font-size:12px;color:var(--muted);padding:8px 10px}
  .faq{background:#fff;border:1px solid var(--line);border-radius:14px;padding:6px 20px;margin:16px 0}
  .faq h3{font-size:16px;margin:16px 0 4px}
  .faq p{font-size:14px;color:#334155;margin:0 0 14px}
  .rev-list{list-style:none;padding:0;margin:12px 0}
  .rev{border-top:1px solid var(--line);padding:12px 0;font-size:14px}
  .rev:first-child{border-top:none}
  .rev-meta{color:var(--muted);font-size:13px;margin-left:8px}
"""


def _seo_clean_name(name) -> str:
    return " ".join(str(name or "").split()).rstrip(" .") or "Local Pro"


def _seo_join(items) -> str:
    items = [str(x) for x in (items or []) if str(x).strip()]
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + " and " + items[-1]


def _seo_service_description(skill_name: str, experience: str, pro_name: str) -> str:
    exp = " ".join(str(experience or "").split())
    if exp:
        return exp[:240]
    low = str(skill_name or "").lower()
    for keys, text in _SEO_SERVICE_DESCRIPTIONS:
        if any(k in low for k in keys):
            return text
    return f"Ask {pro_name} for {skill_name} when you book — describe the job and pick a time."


def _seo_areas(profile: dict, city: str, state: str) -> list:
    """Confirmed service areas: base city plus listed service cities/zones."""
    out = []
    if city:
        out.append(f"{city}, {state}" if state else city)
    for key in ("service_cities", "service_zones"):
        for item in ((profile or {}).get(key) or []):
            if not isinstance(item, str) or not item.strip():
                continue
            c, s = _seo_find_city_in_text(item)
            if not c:
                c, s = _seo_city_from_state_zip(item)
            if c:
                label = f"{c}, {s}" if s else c
                if label not in out:
                    out.append(label)
    return out


def _seo_date_label(value) -> str:
    txt = str(value or "")[:10]
    try:
        y, m, d = int(txt[0:4]), int(txt[5:7]), int(txt[8:10])
        return f"{_MONTHS[m - 1]} {d}, {y}"
    except Exception:
        return ""


def _seo_tasker_view(user: dict, profile: dict) -> dict:
    uid = user.get("user_id") or ""
    name = _seo_clean_name(user.get("name"))
    p = profile or {}
    raw_skills = p.get("skills") or []
    city, state = _seo_tasker_city(user, p)
    where = f"{city}, {state}" if city and state else (city or "")
    service_items, seen = [], set()
    for si, raw in enumerate(raw_skills):
        if isinstance(raw, dict):
            nm = " ".join(str(raw.get("name") or "").split())
            cat = str(raw.get("category_id") or "")
            if nm and not cat:
                cat = _SEO_SKILL_CATEGORIES_LOWER.get(nm.lower(), "")
            status = str(raw.get("status") or "active").lower()
            exp = str(raw.get("experience") or "")
            n_ph = raw.get("photo_count")
            if n_ph is None:
                n_ph = len(raw.get("photos") or [])
            try:
                n_ph = int(n_ph or 0)
            except Exception:
                n_ph = 0
        else:
            nm = " ".join(str(raw or "").split())
            cat = _SEO_SKILL_CATEGORIES_LOWER.get(nm.lower(), "")
            status, exp, n_ph = "active", "", 0
        key = nm.lower()
        # si is the raw index in profile.skills: public photo URLs depend on it.
        if not nm or status not in ("", "active") or key in seen:
            continue
        seen.add(key)
        nm = nm[:80]
        service_items.append({
            "name": nm,
            "cat": cat,
            "desc": _seo_service_description(nm, exp, name),
            "photos": [(si, pi) for pi in range(min(n_ph, 2))],
        })
    services = [x["name"] for x in service_items]
    bio = " ".join(str(p.get("bio") or "").split())
    title = _seo_tasker_title([(x["name"], x["cat"]) for x in service_items], bio)
    if bio:
        excerpt = bio[:155] + ("…" if len(bio) > 155 else "")
    elif services:
        excerpt = "Services: " + ", ".join(services[:4]) + ("…" if len(services) > 4 else "")
    else:
        excerpt = ""
    pic = str(user.get("picture") or "")
    avatar = pic if pic.startswith("http") else (f"/api/users/{uid}/avatar" if uid and pic else "")
    radius = p.get("service_radius_km")
    try:
        radius_miles = int(round(float(radius))) if radius else None
    except Exception:
        radius_miles = None
    photos = []
    for item in service_items:
        for (si, pi) in item["photos"]:
            photos.append({
                "src": f"/api/executors/{uid}/photo/s/{si}/{pi}",
                "alt": f"{item['name']} work by {name}" + (f" in {where}" if where else ""),
                "caption": f"{item['name']} · {where}" if where else item["name"],
            })
    port_count = p.get("portfolio_count")
    if port_count is None:
        port_count = len(p.get("portfolio_photos") or [])
    try:
        port_count = int(port_count or 0)
    except Exception:
        port_count = 0
    for i in range(min(port_count, 4)):
        photos.append({
            "src": f"/api/executors/{uid}/photo/p/{i}",
            "alt": f"Completed work by {name}" + (f" in {where}" if where else ""),
            "caption": f"Completed work · {where}" if where else "Completed work",
        })
    return {
        "user_id": uid,
        "name": name,
        "slug": _seo_tasker_slug(name, uid),
        "city": city,
        "state": state,
        "title": title,
        "bio": bio,
        "services": services,
        "service_items": service_items,
        "categories": sorted(set(x["cat"] for x in service_items if x["cat"])),
        "areas": _seo_areas(p, city, state),
        "photos": photos[:12],
        "excerpt": excerpt,
        "picture": avatar,
        "verified": bool(user.get("identity_verified")),
        "radius_miles": radius_miles,
        "experience_years": p.get("experience_years"),
        "member_since": str(user.get("created_at") or "")[:4],
    }


async def _seo_load_taskers(request: Optional[Request] = None) -> list:
    """Eligible tasker views, sorted by city then name, with unique slugs."""
    try:
        users = await db.users.find(
            {"role": "provider", "is_blocked": {"$ne": True},
             "hidden_from_clients": {"$ne": True}, "search_paused": {"$ne": True}},
            {"_id": 0, "user_id": 1, "name": 1, "email": 1, "address": 1, "latitude": 1,
             "longitude": 1, "picture": 1, "identity_verified": 1, "created_at": 1,
             "search_paused": 1, "role": 1, "is_blocked": 1, "hidden_from_clients": 1},
        ).to_list(500)
        ids = [u.get("user_id") for u in users if u.get("user_id")]
        # Heavy base64 photo data stays in the database: only counts are loaded,
        # and the raw skills order is kept (public photo URLs use skill indexes).
        profs = await db.executor_profiles.aggregate([
            {"$match": {"user_id": {"$in": ids}}},
            {"$project": {
                "_id": 0, "user_id": 1, "bio": 1, "experience_years": 1,
                "service_radius_km": 1, "service_cities": 1, "service_zones": 1,
                "latitude": 1, "longitude": 1,
                "portfolio_count": {"$size": {"$ifNull": ["$portfolio_photos", []]}},
                "skills": {"$map": {
                    "input": {"$ifNull": ["$skills", []]},
                    "as": "s",
                    "in": {"$cond": [
                        {"$eq": [{"$type": "$$s"}, "string"]},
                        "$$s",
                        {
                            "name": "$$s.name",
                            "category_id": "$$s.category_id",
                            "status": "$$s.status",
                            "experience": "$$s.experience",
                            "photo_count": {"$size": {"$ifNull": ["$$s.photos", []]}},
                        },
                    ]},
                }},
            }},
        ]).to_list(500)
    except Exception:
        return []
    pmap = {p.get("user_id"): p for p in profs}
    views, used = [], set()
    for u in users:
        p = pmap.get(u.get("user_id"))
        if not _seo_tasker_eligible(u, p):
            continue
        v = _seo_tasker_view(u, p)
        base, slug, n = v["slug"], v["slug"], 2
        while slug in used:
            slug = f"{base[:70]}-{n}"
            n += 1
        used.add(slug)
        v["slug"] = slug
        views.append(v)
    views.sort(key=lambda x: ((x["city"] or "zzz").lower(), x["name"].lower()))
    return views


def _seo_tasker_card(v: dict) -> str:
    import html as _html
    where = f"{v['city']}, {v['state']}" if v["city"] else "Local pro"
    return (
        f'<a class="card" href="/taskers/{_html.escape(v["slug"])}"><div class="body">'
        f'<h2>{_html.escape(v["name"])}</h2>'
        f'<p style="margin:0 0 8px;font-size:13px;color:#2563eb;font-weight:600">'
        f'{_html.escape(v["title"])} · {_html.escape(where)}</p>'
        f'<p>{_html.escape(v["excerpt"])}</p></div></a>'
    )


@api_router.get("/taskers-render")
async def taskers_render_index(request: Request):
    """Server-rendered tasker directory for SEO. Proxied by Netlify at /taskers."""
    from fastapi.responses import HTMLResponse
    import html as _html
    views = await _seo_load_taskers(request)
    if views:
        cards = "".join(_seo_tasker_card(v) for v in views)
        body = (
            '<a href="/" style="color:#64748b;text-decoration:none;font-size:14px">← Ono-Fix home</a>'
            '<h1>Local Taskers &amp; Home Service Pros</h1>'
            '<p class="lead">Browse trusted local pros on Ono-Fix. Open a profile to see services, '
            'service area and real client reviews, then book online.</p>'
            f'<div class="grid">{cards}</div>'
            '<p style="margin-top:32px"><a href="/services">Browse all services →</a></p>'
        )
        ld = {
            "@context": "https://schema.org",
            "@type": "ItemList",
            "name": "Local taskers on Ono-Fix",
            "url": "https://ono-fix.com/taskers",
            "itemListElement": [
                {
                    "@type": "ListItem",
                    "position": i + 1,
                    "url": f"https://ono-fix.com/taskers/{v['slug']}",
                    "name": f"{v['name']} – {v['title']}",
                }
                for i, v in enumerate(views)
            ],
        }
    else:
        body = (
            '<div class="empty"><h1>Local taskers will appear here soon</h1>'
            '<p>Are you a local pro? <a href="/">Join Ono-Fix</a> to get your own profile page.</p></div>'
        )
        ld = {
            "@context": "https://schema.org",
            "@type": "CollectionPage",
            "name": "Local taskers — Ono-Fix",
            "url": "https://ono-fix.com/taskers",
        }
    html_out = _render_blog_shell(
        title="Local Taskers & Home Service Pros",
        description="Browse trusted local taskers and home service pros on Ono-Fix. See services, service areas and reviews, then book online.",
        canonical="https://ono-fix.com/taskers",
        body_html=body,
        og_image="https://ono-fix.com/onofix-og-v2.png",
        ld_override=ld,
    )
    return HTMLResponse(content=html_out)


@api_router.get("/taskers-render/{slug}")
async def taskers_render_one(slug: str, request: Request):
    """Server-rendered tasker profile for SEO. Proxied by Netlify at /taskers/{slug}."""
    from fastapi.responses import HTMLResponse
    import html as _html
    from urllib.parse import quote as _quote
    esc = _html.escape
    want = (slug or "").strip().lower()
    views = await _seo_load_taskers(request)
    v = next((x for x in views if x["slug"] == want), None)
    if not v:
        body = (
            '<div class="empty"><h1>Profile not found</h1>'
            '<p>This profile may have been moved or is no longer available.</p>'
            '<p><a href="/taskers">← All taskers</a></p></div>'
        )
        return HTMLResponse(
            content=_render_blog_shell("Profile not found", "", "https://ono-fix.com/taskers", body, noindex=True),
            status_code=404,
        )

    uid = v["user_id"]
    name = v["name"]
    city, state = v["city"], v["state"]
    where = f"{city}, {state}" if city and state else (city or "")
    canonical = f"https://ono-fix.com/taskers/{v['slug']}"
    book_base = f"/executor/{uid}?book=1"
    svc_names = v["services"]

    reviews = await db.reviews.find(
        {"provider_id": uid}, {"_id": 0, "rating": 1, "comment": 1, "created_at": 1, "booking_id": 1}
    ).to_list(200)
    total_reviews = len(reviews)
    avg_rating = round(sum(float(r.get("rating") or 0) for r in reviews) / total_reviews, 2) if total_reviews else 0.0

    # Real service category of each review, taken from its booking.
    review_cats = {}
    b_ids = [r.get("booking_id") for r in reviews if r.get("booking_id")]
    if b_ids:
        try:
            for b in await db.bookings.find(
                {"booking_id": {"$in": b_ids}}, {"_id": 0, "booking_id": 1, "category": 1}
            ).to_list(300):
                if b.get("booking_id") and b.get("category"):
                    review_cats[b["booking_id"]] = str(b["category"])
        except Exception:
            review_cats = {}
    cat_names = {}
    cat_ids = sorted(set(v["categories"]) | set(review_cats.values()))
    if cat_ids:
        try:
            for c in await db.categories.find(
                {"category_id": {"$in": cat_ids}}, {"_id": 0, "category_id": 1, "name": 1}
            ).to_list(100):
                if c.get("name"):
                    cat_names[str(c["category_id"])] = str(c["name"])
        except Exception:
            cat_names = {}

    # ── SEO title, H1, meta description (built from the real profile data) ──
    cats_set = set(v["categories"])
    if v["title"] == "Handyman" and cats_set & _SEO_TECH_CATS:
        lead = "Local Handyman & Home Tech"
    elif v["title"] == "Handyman" and "assembly" in cats_set:
        lead = "Local Handyman & Furniture Assembly"
    else:
        lead = f"Local {v['title']}"
    seo_title = f"{name} – {lead}" + (f" in {where}" if where else "")
    h1 = seo_title

    if city == "Chicago" and state == "IL":
        area_phrase = "Chicago and nearby suburbs"
    elif state == "IL" and city:
        area_phrase = f"{city} and the Chicago suburbs"
    elif where:
        area_phrase = f"{where} and nearby areas"
    else:
        area_phrase = "your area"

    meta_desc = ""
    for k in (4, 3, 2, 1):
        if len(svc_names) >= k:
            cand = (
                f"Book {name} for {_seo_join(svc_names[:k])} in {area_phrase}. "
                "See services, work photos, reviews and book online."
            )
            if len(cand) <= 180 or k == 1:
                meta_desc = cand
                break
    if not meta_desc:
        if where:
            meta_desc = (
                f"Book {name}, local {v['title'].lower()} in {where}. "
                "See service area, client reviews and book online on Ono-Fix."
            )
        else:
            meta_desc = (
                f"Book {name}, local {v['title'].lower()} on Ono-Fix. "
                "See services, client reviews and book online."
            )

    # ── About: real bio (if any) + facts generated from the profile ──
    about_bits = [f"{name} is a local {v['title'].lower()} based in {where}." if where
                  else f"{name} is a local {v['title'].lower()} on Ono-Fix."]
    if v["verified"]:
        about_bits.append("Identity verified on Ono-Fix.")
    if svc_names:
        more = f" and {len(svc_names) - 5} more" if len(svc_names) > 5 else ""
        about_bits.append(f"Services include {_seo_join(svc_names[:5])}{more}.")
    if v["radius_miles"]:
        about_bits.append(
            f"{name} serves clients within about {v['radius_miles']} miles of {city or 'the base area'}."
        )
    if v["experience_years"]:
        about_bits.append(f"Experience listed on the profile: {v['experience_years']} years.")
    if total_reviews:
        about_bits.append(
            f"Rated {avg_rating:.1f} out of 5 from {total_reviews} client review{'s' if total_reviews != 1 else ''} on Ono-Fix."
        )
    generated_about = " ".join(about_bits)

    bio = v["bio"]
    if len(bio) > 900:
        bio = bio[:900].rstrip() + "…"
    about_html = (
        '<section class="tp-section" id="about">'
        f'<h2>About {esc(name)}</h2>'
        + (f'<p>{esc(bio)}</p>' if bio else "")
        + f'<p>{esc(generated_about)}</p></section>'
    )

    # ── Hero ──
    pic = v["picture"]
    if pic:
        img_src = ("https://ono-fix.com" + pic) if pic.startswith("/") else pic
        alt_hero = f"{name}, {v['title'].lower()}" + (f" in {where}" if where else "")
        avatar_html = (
            f'<img class="tp-avatar" src="{esc(img_src)}" alt="{esc(alt_hero)}" '
            'width="92" height="92" loading="eager">'
        )
    else:
        avatar_html = f'<div class="tp-avatar-ph" aria-hidden="true">{esc(name[:1].upper())}</div>'
    chips = []
    if v["verified"]:
        chips.append("<li>✓ ID verified</li>")
    if total_reviews:
        chips.append(f'<li>★ {avg_rating:.1f} ({total_reviews} review{"s" if total_reviews != 1 else ""})</li>')
    if v["radius_miles"]:
        chips.append(f"<li>Works within {v['radius_miles']} mi</li>")
    if v["experience_years"]:
        chips.append(f"<li>{esc(str(v['experience_years']))} yrs experience</li>")
    if v["member_since"]:
        chips.append(f"<li>On Ono-Fix since {esc(v['member_since'])}</li>")
    chips_html = f'<ul class="tp-chips">{"".join(chips)}</ul>' if chips else ""
    crumbs = (
        '<nav class="tp-crumbs" aria-label="Breadcrumb">'
        '<a href="/">Home</a> <span class="sep">/</span> '
        '<a href="/taskers">Taskers</a> <span class="sep">/</span> '
        f'<span style="color:#64748b">{esc(name)}</span></nav>'
    )
    hero_html = (
        crumbs
        + '<section class="tp-hero">'
        + avatar_html
        + '<div class="tp-hero-body">'
        + f'<h1>{esc(h1)}</h1>'
        + chips_html
        + f'<a class="cta-btn" href="{esc(book_base)}">Book {esc(name)} →</a>'
        + '</div></section>'
    )

    # ── Services: H3 per service, short description and its own Book button ──
    svc_html = ""
    if v["service_items"]:
        cards = []
        for it in v["service_items"]:
            sname = it["name"]
            href = book_base + (f"&cat={_quote(it['cat'])}" if it["cat"] else "") + f"&skill={_quote(sname)}"
            cards.append(
                '<div class="svc-card">'
                f'<h3>{esc(sname)}</h3>'
                f'<p>{esc(it["desc"])}</p>'
                f'<a class="svc-btn" href="{esc(href)}">Book {esc(sname)}</a>'
                '</div>'
            )
        svc_html = (
            '<section class="tp-section" id="services">'
            f'<h2>Services offered by {esc(name)}</h2>'
            f'<p class="lead">Pick a service to start a booking with {esc(name)} and the service already selected.</p>'
            f'<div class="svc-grid">{"".join(cards)}</div></section>'
        )

    # ── Portfolio: real photos added by the pro ──
    portfolio_html = ""
    if v["photos"]:
        figs = "".join(
            f'<figure class="shot"><img src="{esc(ph["src"])}" alt="{esc(ph["alt"])}" '
            'loading="lazy" width="400" height="300">'
            f'<figcaption>{esc(ph["caption"])}</figcaption></figure>'
            for ph in v["photos"]
        )
        portfolio_html = (
            '<section class="tp-section" id="work">'
            '<h2>Work photos</h2>'
            f'<p class="lead">Photos added by {esc(name)}.</p>'
            f'<div class="shots">{figs}</div></section>'
        )

    # ── Areas I serve ──
    area_lead = []
    if where:
        area_lead.append(f"Based in {where}.")
    if v["radius_miles"]:
        area_lead.append(f"Serves clients within about {v['radius_miles']} miles.")
    area_msg = " ".join(area_lead) or "Serves local clients in the area."
    area_items = "".join(f"<li>{esc(x)}</li>" for x in v["areas"])
    area_html = (
        '<section class="tp-section" id="areas">'
        '<h2>Areas I serve</h2>'
        f'<p>{esc(area_msg)}</p>'
        + (f'<ul class="tp-chips">{area_items}</ul>' if area_items else "")
        + '</section>'
    )

    # ── Real client reviews: rating, date and service category ──
    reviews_html = ""
    if total_reviews:
        ordered = sorted(reviews, key=lambda x: str(x.get("created_at") or ""), reverse=True)
        items = []
        for r in ordered[:8]:
            try:
                rating = max(0, min(5, int(round(float(r.get("rating") or 0)))))
            except Exception:
                rating = 0
            stars = "★" * rating + "☆" * (5 - rating)
            cid = review_cats.get(r.get("booking_id") or "")
            cat_txt = (cat_names.get(cid) or _SEO_CATEGORY_TITLES.get(cid) or "").strip()
            date_txt = _seo_date_label(r.get("created_at"))
            meta_bits = [x for x in (cat_txt, date_txt) if x]
            meta_html = (
                f'<span class="rev-meta">{" · ".join(esc(x) for x in meta_bits)}</span>'
                if meta_bits else ""
            )
            comment = " ".join(str(r.get("comment") or "").split())[:300]
            comment_html = f'<p style="margin:4px 0 0">{esc(comment)}</p>' if comment else ""
            items.append(
                f'<li class="rev"><strong style="color:#f59e0b;letter-spacing:1px">{stars}</strong>'
                f'{meta_html}{comment_html}</li>'
            )
        more_html = (
            f'<p class="meta">Showing the {len(items)} most recent of {total_reviews} reviews.</p>'
            if total_reviews > len(items) else ""
        )
        reviews_html = (
            '<section class="tp-section" id="reviews">'
            '<h2>Client reviews</h2>'
            f'<p><strong>{avg_rating:.1f} ★</strong> from {total_reviews} client '
            f'review{"s" if total_reviews != 1 else ""} on Ono-Fix.</p>'
            f'<ul class="rev-list">{"".join(items)}</ul>{more_html}</section>'
        )

    # ── FAQ, built from the same real profile data ──
    faq = []
    if svc_names:
        more = f" and {len(svc_names) - 6} more services" if len(svc_names) > 6 else ""
        faq.append((
            f"What services does {name} offer?",
            f"{name} offers {_seo_join(svc_names[:6])}{more}, listed on this profile.",
        ))
    if where:
        ans = f"{name} is based in {where}"
        if v["radius_miles"]:
            ans += f" and serves clients within about {v['radius_miles']} miles"
        if len(v["areas"]) > 1:
            ans += f". Listed service areas: {', '.join(v['areas'][:8])}"
        faq.append((f"What areas does {name} serve?", ans + "."))
    faq.append((
        f"How can I book {name}?",
        f"Choose a service on this page or press Book {name} to open the Ono-Fix booking form with "
        f"{name} already selected. Describe the job, pick a date and time, and check the price before you confirm.",
    ))
    faq.append((
        "Can I add photos of my project?",
        "Yes. You can add photos of the job in the Ono-Fix booking form to help the pro understand the work.",
    ))
    faq_html = (
        '<section class="tp-section" id="faq"><h2>Frequently asked questions</h2><div class="faq">'
        + "".join(f"<h3>{esc(q)}</h3><p>{esc(a)}</p>" for q, a in faq)
        + "</div></section>"
    )

    # Internal links: related category landing pages for the pro's services.
    related_cats = []
    if v["categories"]:
        try:
            cats = await db.categories.find(
                {"is_active": True, "category_id": {"$in": v["categories"]}},
                {"_id": 0, "category_id": 1, "name": 1, "parent_id": 1},
            ).to_list(50)
            for c in cats:
                slug_c = _category_slug(c)
                if slug_c and c.get("name"):
                    related_cats.append((slug_c, c["name"]))
        except Exception:
            related_cats = []
    related_cats_html = ""
    if related_cats:
        lis = "".join(
            f'<li><a href="/services/{esc(s)}">{esc(n)}</a></li>'
            for s, n in related_cats[:8]
        )
        related_cats_html = f'<h2>Related services on Ono-Fix</h2><ul class="links">{lis}</ul>'

    others = [x for x in views if x["user_id"] != uid and v["city"] and x["city"] == v["city"]]
    if not others:
        others = [x for x in views if x["user_id"] != uid]
    others = others[:6]
    others_html = ""
    if others:
        lis = "".join(
            f'<li><a href="/taskers/{esc(x["slug"])}">'
            f'{esc(x["name"])} – {esc(x["title"])}'
            f'{" in " + esc(x["city"] + ", " + (x["state"] or "")) if x["city"] else ""}</a></li>'
            for x in others
        )
        others_html = f'<h2>Other pros on Ono-Fix</h2><ul class="links">{lis}</ul>'

    cta_block = (
        '<div class="cta-block" id="book">'
        f'<h3>Book {esc(name)}</h3>'
        f'<p>Start a booking with {esc(name)} already selected. Describe the job or add a photo, '
        'pick a time, and see upfront pricing before any work starts.</p>'
        f'<a class="cta-btn" href="{esc(book_base)}">Book {esc(name)} →</a>'
        '</div>'
        '<p style="margin-top:16px"><a href="/taskers">See all local taskers →</a></p>'
    )

    body = (
        hero_html + about_html + svc_html + portfolio_html + area_html
        + reviews_html + faq_html + related_cats_html + cta_block + others_html
    )

    # Structured data: ProfilePage + Person + Service (with offer catalog) + BreadcrumbList.
    person = {
        "@type": "Person",
        "@id": canonical + "#person",
        "name": name,
        "jobTitle": v["title"],
        "url": canonical,
        "description": generated_about[:300],
        "worksFor": {"@type": "Organization", "name": "Ono-Fix", "url": "https://ono-fix.com"},
    }
    if pic:
        person["image"] = ("https://ono-fix.com" + pic) if pic.startswith("/") else pic
    if city:
        person["address"] = {
            "@type": "PostalAddress",
            "addressLocality": city,
            "addressRegion": state or "",
            "addressCountry": "US",
        }
    if svc_names:
        person["knowsAbout"] = svc_names[:10]
    if total_reviews:
        person["aggregateRating"] = {
            "@type": "AggregateRating",
            "ratingValue": avg_rating,
            "reviewCount": total_reviews,
        }
    service_ld = {
        "@type": "Service",
        "@id": canonical + "#service",
        "serviceType": v["title"],
        "name": f"{v['title']} in {where}" if where else v["title"],
        "provider": {"@id": canonical + "#person"},
        "url": canonical,
    }
    if city:
        service_ld["areaServed"] = {
            "@type": "City", "name": city, "addressRegion": state or "", "addressCountry": "US",
        }
    if svc_names:
        service_ld["hasOfferCatalog"] = {
            "@type": "OfferCatalog",
            "name": f"Services by {name}",
            "itemListElement": [
                {"@type": "Offer", "itemOffered": {"@type": "Service", "name": s}}
                for s in svc_names[:24]
            ],
        }
    ld = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "ProfilePage",
                "@id": canonical + "#page",
                "url": canonical,
                "name": seo_title,
                "description": meta_desc,
                "mainEntity": {"@id": canonical + "#person"},
                "breadcrumb": {"@id": canonical + "#breadcrumbs"},
            },
            person,
            service_ld,
            {
                "@type": "BreadcrumbList",
                "@id": canonical + "#breadcrumbs",
                "itemListElement": [
                    {"@type": "ListItem", "position": 1, "name": "Home", "item": "https://ono-fix.com/"},
                    {"@type": "ListItem", "position": 2, "name": "Taskers", "item": "https://ono-fix.com/taskers"},
                    {"@type": "ListItem", "position": 3, "name": name, "item": canonical},
                ],
            },
        ],
    }
    html_out = _render_blog_shell(
        title=seo_title,
        description=meta_desc,
        canonical=canonical,
        body_html=body,
        og_image="https://ono-fix.com/onofix-og-v2.png",
        ld_override=ld,
        extra_css=_SEO_PROFILE_CSS,
    )
    return HTMLResponse(content=html_out)


@api_router.post("/webhook/stripe")
async def stripe_webhook(request: Request):
    """Handle Stripe webhook events (best-effort signature check if secret configured)."""
    body = await request.body()
    signature = request.headers.get("Stripe-Signature")

    if not await _stripe_init():
        raise HTTPException(status_code=500, detail="Stripe not configured")
    import stripe as _stripe

    keys = await _get_integration_keys()
    webhook_secret = keys.get("stripe_webhook_secret")

    try:
        if webhook_secret and signature:
            event = _stripe.Webhook.construct_event(body, signature, webhook_secret)
        else:
            # No webhook secret configured — accept the body unverified (dev only)
            import json as _json
            event = _json.loads(body)
    except Exception as e:
        logger.error("Stripe webhook verify failed: %s", e)
        raise HTTPException(status_code=400, detail="Invalid signature")

    et = event.get("type") if isinstance(event, dict) else event["type"]
    data = (event.get("data") if isinstance(event, dict) else event["data"])["object"]

    if et == "checkout.session.completed":
        session_id = data.get("id")
        payment_status = data.get("payment_status") or "paid"
        await db.payment_transactions.update_one(
            {"session_id": session_id},
            {"$set": {"payment_status": payment_status, "updated_at": datetime.now(timezone.utc)}},
        )
        # Look up the booking and mark paid
        txn = await db.payment_transactions.find_one({"session_id": session_id}, {"_id": 0, "booking_id": 1, "user_id": 1})
        if txn and txn.get("booking_id"):
            await db.bookings.update_one(
                {"booking_id": txn["booking_id"]},
                {"$set": {"payment_status": "paid", "paid_at": datetime.now(timezone.utc)}},
            )
            # Notify the client
            if txn.get("user_id"):
                await notify_user(
                    txn["user_id"],
                    "payment_received",
                    "Payment received",
                    "Thank you! Your payment was successful. Funds were automatically transferred to the pro.",
                    related_id=txn["booking_id"],
                    related_type="booking",
                )

    elif et and str(et).startswith("identity.verification_session."):
        provider_id = (data.get("metadata") or {}).get("provider_id")
        if provider_id:
            if et == "identity.verification_session.verified":
                await _apply_identity_verified(provider_id, data)
            elif et == "identity.verification_session.processing":
                await db.users.update_one(
                    {"user_id": provider_id, "identity_verified": {"$ne": True}},
                    {"$set": {"identity_status": "processing"}},
                )
            elif et == "identity.verification_session.requires_input":
                err = data.get("last_error") or {}
                await db.users.update_one(
                    {"user_id": provider_id, "identity_verified": {"$ne": True}},
                    {"$set": {"identity_status": "requires_input",
                              "identity_last_error": {"code": err.get("code"), "reason": err.get("reason")}}},
                )

    return {"received": True}

# ==================== ESCROW / HOLD PAYMENT SYSTEM ====================

class EscrowHold(BaseModel):
    hold_id: str
    booking_id: str
    client_id: str
    tasker_id: Optional[str] = None
    amount: float
    currency: str = "USD"
    status: str = "held"  # held, released, refunded, cancelled
    payment_intent_id: Optional[str] = None
    held_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    released_at: Optional[datetime] = None
    refunded_at: Optional[datetime] = None
    release_reason: Optional[str] = None

@api_router.post("/escrow/hold")
async def create_escrow_hold(
    booking_id: str,
    current_user: User = Depends(get_current_user)
):
    """Create escrow hold for a booking payment"""
    booking = await db.bookings.find_one({"booking_id": booking_id}, {"_id": 0})
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")

    if booking["client_id"] != current_user.user_id and current_user.role != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Access denied")

    settings = await get_settings()
    if not settings.use_payment_hold:
        raise HTTPException(status_code=400, detail="Payment hold is not enabled")

    # Check if already held
    existing = await db.escrow_holds.find_one({
        "booking_id": booking_id,
        "status": "held"
    })
    if existing:
        raise HTTPException(status_code=400, detail="Payment already held for this booking")

    hold_id = f"hold_{uuid.uuid4().hex[:12]}"

    hold = {
        "hold_id": hold_id,
        "booking_id": booking_id,
        "client_id": booking["client_id"],
        "tasker_id": booking.get("provider_id"),
        "amount": booking["total_price"],
        "currency": "USD",
        "status": "held",
        "held_at": datetime.now(timezone.utc)
    }

    await db.escrow_holds.insert_one(hold)

    # Update booking status
    await db.bookings.update_one(
        {"booking_id": booking_id},
        {"$set": {
            "status": BookingStatus.HOLD_PLACED,
            "payment_hold_placed": True,
            "updated_at": datetime.now(timezone.utc)
        }}
    )

    # Log status change
    await log_status_change(
        booking_id, "booking", booking.get("status"), BookingStatus.HOLD_PLACED,
        current_user.user_id, "Payment hold placed"
    )

    hold.pop("_id", None)
    return hold

@api_router.post("/escrow/release")
async def release_escrow(
    booking_id: str,
    release_reason: str = "Job completed successfully",
    current_user: User = Depends(get_current_user)
):
    """Release escrow funds to tasker after job completion"""
    booking = await db.bookings.find_one({"booking_id": booking_id}, {"_id": 0})
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")

    # Only client or admin can release
    if booking["client_id"] != current_user.user_id and current_user.role != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Access denied")

    # Find active hold
    hold = await db.escrow_holds.find_one({
        "booking_id": booking_id,
        "status": "held"
    }, {"_id": 0})

    if not hold:
        raise HTTPException(status_code=404, detail="No active hold found for this booking")

    # Update hold status
    await db.escrow_holds.update_one(
        {"hold_id": hold["hold_id"]},
        {"$set": {
            "status": "released",
            "released_at": datetime.now(timezone.utc),
            "release_reason": release_reason
        }}
    )

    # Update booking
    await db.bookings.update_one(
        {"booking_id": booking_id},
        {"$set": {
            "status": BookingStatus.PAID,
            "payment_captured": True,
            "payment_status": "paid",
            "updated_at": datetime.now(timezone.utc)
        }}
    )

    # Create payout record for tasker
    if booking.get("provider_id"):
        settings = await get_settings()
        commission = hold["amount"] * (settings.admin_commission_percentage / 100)
        net_amount = hold["amount"] - commission

        payout_id = f"payout_{uuid.uuid4().hex[:12]}"
        payout = {
            "payout_id": payout_id,
            "user_id": booking["provider_id"],
            "payout_account_id": None,  # Will be filled when tasker has account
            "amount": hold["amount"],
            "currency": "USD",
            "status": "pending",
            "job_ids": [booking_id],
            "commission_deducted": round(commission, 2),
            "net_amount": round(net_amount, 2),
            "scheduled_date": datetime.now(timezone.utc) + timedelta(days=settings.payout_delay_days),
            "created_at": datetime.now(timezone.utc)
        }
        await db.payouts.insert_one(payout)

    # Log status change
    await log_status_change(
        booking_id, "booking", BookingStatus.HOLD_PLACED, BookingStatus.PAID,
        current_user.user_id, release_reason
    )

    return {"message": "Escrow released successfully", "booking_id": booking_id}

@api_router.post("/escrow/refund")
async def refund_escrow(
    booking_id: str,
    refund_reason: str,
    refund_amount: Optional[float] = None,  # Full refund if None
    current_user: User = Depends(get_current_user)
):
    """Refund escrow funds to client"""
    booking = await db.bookings.find_one({"booking_id": booking_id}, {"_id": 0})
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")

    # Only admin can refund
    if current_user.role != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Only admin can process refunds")

    # Find active hold
    hold = await db.escrow_holds.find_one({
        "booking_id": booking_id,
        "status": "held"
    }, {"_id": 0})

    if not hold:
        raise HTTPException(status_code=404, detail="No active hold found for this booking")

    actual_refund = refund_amount if refund_amount else hold["amount"]

    # Update hold status
    await db.escrow_holds.update_one(
        {"hold_id": hold["hold_id"]},
        {"$set": {
            "status": "refunded",
            "refunded_at": datetime.now(timezone.utc),
            "release_reason": refund_reason
        }}
    )

    # Create refund record
    refund_id = f"refund_{uuid.uuid4().hex[:12]}"
    refund = {
        "refund_id": refund_id,
        "booking_id": booking_id,
        "user_id": booking["client_id"],
        "amount": actual_refund,
        "reason": refund_reason,
        "status": "completed",
        "approved_by": current_user.user_id,
        "approved_at": datetime.now(timezone.utc),
        "processed_at": datetime.now(timezone.utc),
        "created_at": datetime.now(timezone.utc)
    }
    await db.refunds.insert_one(refund)

    # Update booking
    await db.bookings.update_one(
        {"booking_id": booking_id},
        {"$set": {
            "status": BookingStatus.CANCELLED_BY_CLIENT,
            "payment_status": "refunded",
            "updated_at": datetime.now(timezone.utc)
        }}
    )

    return {"message": "Refund processed", "refund_amount": actual_refund}

@api_router.get("/escrow/status/{booking_id}")
async def get_escrow_status(
    booking_id: str,
    current_user: User = Depends(get_current_user)
):
    """Get escrow status for a booking"""
    booking = await db.bookings.find_one({"booking_id": booking_id}, {"_id": 0})
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")

    # Check access
    if current_user.role != UserRole.ADMIN:
        if booking["client_id"] != current_user.user_id and booking.get("provider_id") != current_user.user_id:
            raise HTTPException(status_code=403, detail="Access denied")

    hold = await db.escrow_holds.find_one({"booking_id": booking_id}, {"_id": 0})

    return {
        "booking_id": booking_id,
        "has_hold": hold is not None,
        "hold": hold,
        "booking_status": booking.get("status"),
        "payment_status": booking.get("payment_status")
    }

class ProfileUpdate(BaseModel):
    name: Optional[str] = None
    full_name: Optional[str] = None  # alias for name
    phone: Optional[str] = None
    address: Optional[str] = None
    telegram_chat_id: Optional[str] = None
    picture: Optional[str] = None

# User Profile Routes
@api_router.put("/users/profile")
async def update_profile(
    profile_data: ProfileUpdate,
    current_user: User = Depends(get_current_user)
):
    update_data = {}
    # Accept both 'name' and 'full_name'
    new_name = profile_data.full_name or profile_data.name
    if new_name:
        update_data["name"] = new_name
        update_data["full_name"] = new_name
    if profile_data.phone:
        update_data["phone"] = profile_data.phone
    if profile_data.address is not None:
        update_data["address"] = profile_data.address
    if profile_data.telegram_chat_id:
        update_data["telegram_chat_id"] = profile_data.telegram_chat_id
    if profile_data.picture is not None:
        update_data["picture"] = profile_data.picture if profile_data.picture else None

    if update_data:
        await db.users.update_one(
            {"user_id": current_user.user_id},
            {"$set": update_data}
        )

    updated_user = await db.users.find_one({"user_id": current_user.user_id}, {"_id": 0, "password_hash": 0})
    return updated_user

# ==================== OFFERS ENDPOINTS ====================

@api_router.post("/offers")
async def create_offer(offer_data: OfferCreate, current_user: User = Depends(get_current_user)):
    """Tasker creates an offer for a task"""
    if current_user.role != UserRole.PROVIDER:
        raise HTTPException(status_code=403, detail="Only taskers can create offers")

    # Check booking exists and allows offers
    booking = await db.bookings.find_one({"booking_id": offer_data.booking_id}, {"_id": 0})
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")

    if not booking.get("allow_offers"):
        raise HTTPException(status_code=400, detail="This task doesn't accept offers")

    if booking["status"] not in [BookingStatus.POSTED, BookingStatus.OFFERING]:
        raise HTTPException(status_code=400, detail="Cannot send offer for this task status")

    # Check if already sent offer
    existing = await db.offers.find_one({
        "booking_id": offer_data.booking_id,
        "tasker_id": current_user.user_id,
        "status": OfferStatus.PENDING
    })
    if existing:
        raise HTTPException(status_code=400, detail="You already have a pending offer")

    offer_id = f"offer_{uuid.uuid4().hex[:12]}"
    offer = Offer(
        offer_id=offer_id,
        tasker_id=current_user.user_id,
        **offer_data.dict()
    )

    await db.offers.insert_one(offer.dict())

    # Update booking offers count
    await db.bookings.update_one(
        {"booking_id": offer_data.booking_id},
        {"$inc": {"offers_count": 1}, "$set": {"status": BookingStatus.OFFERING}}
    )

    return offer.dict()

@api_router.get("/offers/booking/{booking_id}")
async def get_booking_offers(booking_id: str, current_user: User = Depends(get_current_user)):
    """Get all offers for a booking (client or admin)"""
    booking = await db.bookings.find_one({"booking_id": booking_id}, {"_id": 0})
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")

    # Only client owner or admin
    if current_user.role != UserRole.ADMIN and booking["client_id"] != current_user.user_id:
        raise HTTPException(status_code=403, detail="Access denied")

    offers = await db.offers.find({"booking_id": booking_id}, {"_id": 0}).to_list(100)

    # Enrich with tasker info
    for offer in offers:
        tasker = await db.users.find_one({"user_id": offer["tasker_id"]}, {"_id": 0, "password_hash": 0})
        offer["tasker"] = tasker
        profile = await db.executor_profiles.find_one({"user_id": offer["tasker_id"]}, {"_id": 0})
        offer["tasker_profile"] = profile

    return offers

@api_router.get("/offers/my")
async def get_my_offers(current_user: User = Depends(get_current_user)):
    """Tasker gets their sent offers"""
    if current_user.role != UserRole.PROVIDER:
        raise HTTPException(status_code=403, detail="Only taskers have offers")

    offers = await db.offers.find({"tasker_id": current_user.user_id}, {"_id": 0}).to_list(100)

    for offer in offers:
        booking = await db.bookings.find_one({"booking_id": offer["booking_id"]}, {"_id": 0})
        offer["booking"] = booking

    return offers

@api_router.post("/offers/{offer_id}/accept")
async def accept_offer(offer_id: str, current_user: User = Depends(get_current_user)):
    """Client accepts an offer"""
    offer = await db.offers.find_one({"offer_id": offer_id}, {"_id": 0})
    if not offer:
        raise HTTPException(status_code=404, detail="Offer not found")

    booking = await db.bookings.find_one({"booking_id": offer["booking_id"]}, {"_id": 0})
    if booking["client_id"] != current_user.user_id and current_user.role != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Only booking owner can accept offers")

    # Update offer status
    await db.offers.update_one(
        {"offer_id": offer_id},
        {"$set": {"status": OfferStatus.ACCEPTED}}
    )

    # Decline other offers
    await db.offers.update_many(
        {"booking_id": offer["booking_id"], "offer_id": {"$ne": offer_id}},
        {"$set": {"status": OfferStatus.DECLINED}}
    )

    # Update booking
    await db.bookings.update_one(
        {"booking_id": offer["booking_id"]},
        {"$set": {
            "status": BookingStatus.ASSIGNED,
            "provider_id": offer["tasker_id"],
            "final_price": offer["proposed_price"],
            "selected_offer_id": offer_id
        }}
    )

    return {"message": "Offer accepted", "offer_id": offer_id}

@api_router.post("/offers/{offer_id}/decline")
async def decline_offer(offer_id: str, current_user: User = Depends(get_current_user)):
    """Client declines an offer"""
    offer = await db.offers.find_one({"offer_id": offer_id}, {"_id": 0})
    if not offer:
        raise HTTPException(status_code=404, detail="Offer not found")

    booking = await db.bookings.find_one({"booking_id": offer["booking_id"]}, {"_id": 0})
    if booking["client_id"] != current_user.user_id and current_user.role != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Only booking owner can decline offers")

    await db.offers.update_one(
        {"offer_id": offer_id},
        {"$set": {"status": OfferStatus.DECLINED}}
    )

    return {"message": "Offer declined"}

@api_router.delete("/offers/{offer_id}")
async def withdraw_offer(offer_id: str, current_user: User = Depends(get_current_user)):
    """Tasker withdraws their offer"""
    offer = await db.offers.find_one({"offer_id": offer_id}, {"_id": 0})
    if not offer:
        raise HTTPException(status_code=404, detail="Offer not found")

    if offer["tasker_id"] != current_user.user_id:
        raise HTTPException(status_code=403, detail="Can only withdraw your own offers")

    if offer["status"] != OfferStatus.PENDING:
        raise HTTPException(status_code=400, detail="Can only withdraw pending offers")

    await db.offers.update_one(
        {"offer_id": offer_id},
        {"$set": {"status": OfferStatus.WITHDRAWN}}
    )

    await db.bookings.update_one(
        {"booking_id": offer["booking_id"]},
        {"$inc": {"offers_count": -1}}
    )

    return {"message": "Offer withdrawn"}

# ==================== DISPUTES ENDPOINTS ====================

@api_router.post("/disputes")
async def create_dispute(dispute_data: DisputeCreate, current_user: User = Depends(get_current_user)):
    """Create a dispute for a booking"""
    booking = await db.bookings.find_one({"booking_id": dispute_data.booking_id}, {"_id": 0})
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")

    # Check user is part of booking
    if current_user.user_id not in [booking["client_id"], booking.get("provider_id")]:
        raise HTTPException(status_code=403, detail="You're not part of this booking")

    # Determine against whom
    against = booking["provider_id"] if current_user.user_id == booking["client_id"] else booking["client_id"]

    dispute_id = f"dispute_{uuid.uuid4().hex[:12]}"
    dispute = Dispute(
        dispute_id=dispute_id,
        booking_id=dispute_data.booking_id,
        raised_by=current_user.user_id,
        against=against,
        reason=dispute_data.reason,
        description=dispute_data.description
    )

    await db.disputes.insert_one(dispute.dict())

    # Update booking status
    await db.bookings.update_one(
        {"booking_id": dispute_data.booking_id},
        {"$set": {"status": BookingStatus.DISPUTE}}
    )

    return dispute.dict()

@api_router.get("/disputes")
async def get_disputes(current_user: User = Depends(get_current_user)):
    """Get disputes (admin sees all, users see their own)"""
    if current_user.role == UserRole.ADMIN:
        disputes = await db.disputes.find({}, {"_id": 0}).to_list(100)
    else:
        disputes = await db.disputes.find(
            {"$or": [{"raised_by": current_user.user_id}, {"against": current_user.user_id}]},
            {"_id": 0}
        ).to_list(100)

    for dispute in disputes:
        booking = await db.bookings.find_one({"booking_id": dispute["booking_id"]}, {"_id": 0})
        dispute["booking"] = booking

    return disputes

@api_router.put("/admin/disputes/{dispute_id}")
async def resolve_dispute(
    dispute_id: str,
    status: str,
    resolution: Optional[str] = None,
    refund_amount: Optional[float] = None,
    admin_notes: Optional[str] = None,
    current_user: User = Depends(require_admin)
):
    """Admin resolves a dispute"""
    dispute = await db.disputes.find_one({"dispute_id": dispute_id}, {"_id": 0})
    if not dispute:
        raise HTTPException(status_code=404, detail="Dispute not found")

    update_data = {
        "status": status,
        "resolution": resolution,
        "admin_notes": admin_notes
    }
    if refund_amount is not None:
        update_data["refund_amount"] = refund_amount
    if status in ["resolved", "closed"]:
        update_data["resolved_at"] = datetime.now(timezone.utc)

    await db.disputes.update_one(
        {"dispute_id": dispute_id},
        {"$set": update_data}
    )

    return {"message": "Dispute updated"}

# ==================== PROMO CODES ENDPOINTS ====================

@api_router.post("/admin/promo-codes")
async def create_promo_code(promo_data: PromoCodeCreate, current_user: User = Depends(require_admin)):
    """Admin creates promo code"""
    # Check code doesn't exist
    existing = await db.promo_codes.find_one({"code": promo_data.code.upper()})
    if existing:
        raise HTTPException(status_code=400, detail="Code already exists")

    code_id = f"promo_{uuid.uuid4().hex[:8]}"
    promo = PromoCode(
        code_id=code_id,
        code=promo_data.code.upper(),
        discount_type=promo_data.discount_type,
        discount_value=promo_data.discount_value,
        min_order_amount=promo_data.min_order_amount,
        max_uses=promo_data.max_uses,
        valid_from=datetime.fromisoformat(promo_data.valid_from) if promo_data.valid_from else None,
        valid_until=datetime.fromisoformat(promo_data.valid_until) if promo_data.valid_until else None
    )

    await db.promo_codes.insert_one(promo.dict())
    return promo.dict()

@api_router.get("/admin/promo-codes")
async def get_promo_codes(current_user: User = Depends(require_admin)):
    """Get all promo codes"""
    codes = await db.promo_codes.find({}, {"_id": 0}).to_list(100)
    return codes

@api_router.delete("/admin/promo-codes/{code_id}")
async def delete_promo_code(code_id: str, current_user: User = Depends(require_admin)):
    """Delete promo code"""
    result = await db.promo_codes.delete_one({"code_id": code_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Code not found")
    return {"message": "Code deleted"}

@api_router.post("/promo-codes/validate")
async def validate_promo_code(code: str, amount: float, current_user: User = Depends(get_current_user)):
    """Validate and calculate discount for promo code"""
    promo = await db.promo_codes.find_one({"code": code.upper(), "is_active": True}, {"_id": 0})
    if not promo:
        raise HTTPException(status_code=404, detail="Invalid or expired code")

    now = datetime.now(timezone.utc)
    if promo.get("valid_from") and promo["valid_from"] > now:
        raise HTTPException(status_code=400, detail="Code not yet valid")
    if promo.get("valid_until") and promo["valid_until"] < now:
        raise HTTPException(status_code=400, detail="Code expired")
    if promo.get("max_uses") and promo["uses_count"] >= promo["max_uses"]:
        raise HTTPException(status_code=400, detail="Code usage limit reached")
    if promo.get("min_order_amount") and amount < promo["min_order_amount"]:
        raise HTTPException(status_code=400, detail=f"Minimum order amount is ${promo['min_order_amount']}")

    # Calculate discount
    if promo["discount_type"] == "percent":
        discount = amount * (promo["discount_value"] / 100)
    else:
        discount = min(promo["discount_value"], amount)

    return {
        "valid": True,
        "discount": round(discount, 2),
        "final_amount": round(amount - discount, 2),
        "code": promo["code"]
    }

# ==================== CATEGORIES ENDPOINTS ====================

class CategoryCreateRequest(BaseModel):
    name: str
    category_id: Optional[str] = None  # optional custom slug, e.g. security_access
    description: Optional[str] = None
    icon: Optional[str] = None
    image: Optional[str] = None  # base64 data URL for cover photo
    parent_id: Optional[str] = None
    commission_rate: Optional[float] = 0.0  # platform commission %
    recommended_price: Optional[float] = None  # recommended price for executor

class CategoryUpdateRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    icon: Optional[str] = None
    image: Optional[str] = None
    parent_id: Optional[str] = None
    commission_rate: Optional[float] = None
    recommended_price: Optional[float] = None
    is_active: Optional[bool] = None


@api_router.get("/categories")
async def get_categories(include_image: bool = False):
    """Get all active service categories (public).

    The cover image is excluded by default because it's a base64 data URL
    that can be 5-10 MB per category, which makes the home grid request
    timeout on mobile networks. Frontend uses a fallback Unsplash photo
    based on the category id; to fetch the actual cover image pass
    ?include_image=true or call GET /api/categories/{id}.
    """
    projection = {"_id": 0} if include_image else {"_id": 0, "image": 0}
    categories = await db.categories.find({"is_active": True}, projection).to_list(100)
    if not categories:
        # Return enum values if no custom categories
        return [{"id": cat.value, "name": cat.value.replace("_", " ").title()} for cat in ServiceCategory]
    # Flag presence of image so the frontend knows it's available on demand
    if not include_image:
        for c in categories:
            c["has_image"] = False  # placeholder; populated below from a 2nd query
        # One small query to mark which categories have an image — uses
        # projection so it doesn't pull the actual bytes.
        ids_with_image = await db.categories.find(
            {"is_active": True, "image": {"$ne": None, "$exists": True}},
            {"_id": 0, "category_id": 1},
        ).to_list(100)
        with_image_ids = {x["category_id"] for x in ids_with_image if x.get("category_id")}
        for c in categories:
            c["has_image"] = (c.get("category_id") in with_image_ids)
    return categories


@api_router.get("/categories/{category_id}")
async def get_category_one(category_id: str):
    """Get a single category including its cover image (full payload)."""
    c = await db.categories.find_one({"category_id": category_id}, {"_id": 0})
    if not c:
        raise HTTPException(status_code=404, detail="Category not found")
    return c


@api_router.get("/admin/categories")
async def admin_get_categories(
    include_inactive: bool = True,
    include_image: bool = False,
    current_user: User = Depends(require_admin)
):
    """Admin: get all categories. Image excluded by default for performance —
    the edit modal fetches the single category via /admin/categories/{id}.
    """
    query = {} if include_inactive else {"is_active": True}
    projection = {"_id": 0} if include_image else {"_id": 0, "image": 0}
    categories = await db.categories.find(query, projection).sort("created_at", -1).to_list(500)
    if not include_image:
        ids_with_image = await db.categories.find(
            {"image": {"$ne": None, "$exists": True}},
            {"_id": 0, "category_id": 1},
        ).to_list(500)
        with_image_ids = {x["category_id"] for x in ids_with_image if x.get("category_id")}
        for c in categories:
            c["has_image"] = (c.get("category_id") in with_image_ids)
    return categories


@api_router.get("/admin/categories/{category_id}")
async def admin_get_category_one(
    category_id: str,
    current_user: User = Depends(require_admin)
):
    """Admin: fetch a single category with full payload (image included)."""
    c = await db.categories.find_one({"category_id": category_id}, {"_id": 0})
    if not c:
        raise HTTPException(status_code=404, detail="Category not found")
    return c


@api_router.post("/admin/categories")
async def create_category(
    payload: CategoryCreateRequest,
    current_user: User = Depends(require_admin)
):
    """Admin creates a category. Accepts JSON body (supports base64 image)."""
    cat_id = f"cat_{uuid.uuid4().hex[:8]}"
    if payload.category_id and payload.category_id.strip():
        desired = re.sub(r"[^a-z0-9]+", "_", payload.category_id.strip().lower()).strip("_")
        if not desired:
            raise HTTPException(status_code=400, detail="Category ID must contain letters or numbers")
        if await db.categories.find_one({"category_id": desired}):
            raise HTTPException(status_code=400, detail=f"Category ID '{desired}' is already used")
        cat_id = desired

    parent_id = (payload.parent_id or "").strip() or None
    if parent_id:
        parent = await db.categories.find_one({"category_id": parent_id})
        if not parent:
            raise HTTPException(status_code=400, detail="Parent category not found")
        if parent.get("parent_id"):
            raise HTTPException(status_code=400, detail="Parent category is already a subcategory")

    category = {
        "category_id": cat_id,
        "name": payload.name,
        "description": payload.description,
        "icon": payload.icon,
        "image": payload.image,
        "parent_id": parent_id,
        "commission_rate": float(payload.commission_rate or 0.0),
        "recommended_price": float(payload.recommended_price) if payload.recommended_price is not None else None,
        "is_active": True,
        "created_at": datetime.now(timezone.utc)
    }
    await db.categories.insert_one(category)
    category.pop("_id", None)
    return category


@api_router.put("/admin/categories/{category_id}")
async def update_category(
    category_id: str,
    payload: CategoryUpdateRequest,
    current_user: User = Depends(require_admin)
):
    """Admin updates a category. Accepts JSON body (supports base64 image)."""
    existing = await db.categories.find_one({"category_id": category_id})
    if not existing:
        raise HTTPException(status_code=404, detail="Category not found")

    update_data = {}
    data = payload.model_dump(exclude_unset=True)

    if "name" in data and data["name"] is not None:
        update_data["name"] = data["name"]
    if "description" in data:
        update_data["description"] = data["description"]
    if "icon" in data:
        update_data["icon"] = data["icon"]
    if "image" in data:
        update_data["image"] = data["image"]
    if "parent_id" in data:
        parent_id = (data["parent_id"] or "").strip() or None
        if parent_id:
            if parent_id == category_id:
                raise HTTPException(status_code=400, detail="A category cannot be its own parent")
            parent = await db.categories.find_one({"category_id": parent_id})
            if not parent:
                raise HTTPException(status_code=400, detail="Parent category not found")
            if parent.get("parent_id"):
                raise HTTPException(status_code=400, detail="Parent category is already a subcategory")
        update_data["parent_id"] = parent_id
    if "commission_rate" in data and data["commission_rate"] is not None:
        update_data["commission_rate"] = float(data["commission_rate"])
    if "recommended_price" in data:
        update_data["recommended_price"] = (
            float(data["recommended_price"]) if data["recommended_price"] is not None else None
        )
    if "is_active" in data and data["is_active"] is not None:
        update_data["is_active"] = bool(data["is_active"])

    if not update_data:
        raise HTTPException(status_code=400, detail="No fields to update")

    update_data["updated_at"] = datetime.now(timezone.utc)
    await db.categories.update_one({"category_id": category_id}, {"$set": update_data})
    updated = await db.categories.find_one({"category_id": category_id}, {"_id": 0})
    return updated or {"message": "Category updated"}


@api_router.post("/admin/categories/cleanup-oversized-images")
async def cleanup_oversized_category_images(
    max_kb: int = 500,
    current_user: User = Depends(require_admin)
):
    """Clear cover image from categories whose image exceeds `max_kb` KB.

    Used as a one-shot fix after legacy admins uploaded multi-MB phone
    photos before frontend compression existed — those entries make
    GET /api/categories time out for clients.
    """
    threshold_bytes = max_kb * 1024
    docs = await db.categories.find(
        {"image": {"$ne": None, "$exists": True}},
        {"_id": 0, "category_id": 1, "image": 1, "name": 1},
    ).to_list(500)
    cleared = []
    for d in docs:
        img = d.get("image") or ""
        if len(img) > threshold_bytes:
            await db.categories.update_one(
                {"category_id": d["category_id"]},
                {"$set": {"image": None, "updated_at": datetime.now(timezone.utc)}},
            )
            cleared.append({"category_id": d["category_id"], "name": d.get("name"), "size_kb": round(len(img) / 1024, 1)})
    return {"cleared": cleared, "count": len(cleared), "threshold_kb": max_kb}


class ProviderLocationUpdate(BaseModel):
    user_id: str
    city: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    service_radius_km: Optional[float] = None
    service_cities: Optional[List[str]] = None


@api_router.post("/admin/providers/{user_id}/set-location")
async def admin_set_provider_location(
    user_id: str,
    payload: ProviderLocationUpdate,
    current_user: User = Depends(require_admin)
):
    """Admin: manually set a provider's service-area location.

    Used to fix providers whose profile has stale/default coordinates
    (e.g. Chicago defaults instead of Kyiv) so that geo-filtered search
    correctly returns them for nearby clients.
    """
    user = await db.users.find_one({"user_id": user_id, "role": "provider"}, {"_id": 0})
    if not user:
        raise HTTPException(status_code=404, detail="Provider not found")

    profile_update: Dict[str, Any] = {}
    user_update: Dict[str, Any] = {}
    if payload.city is not None:
        profile_update["city"] = payload.city
        user_update["city"] = payload.city
    if payload.latitude is not None:
        profile_update["latitude"] = float(payload.latitude)
        user_update["latitude"] = float(payload.latitude)
    if payload.longitude is not None:
        profile_update["longitude"] = float(payload.longitude)
        user_update["longitude"] = float(payload.longitude)
    if payload.service_radius_km is not None:
        profile_update["service_radius_km"] = float(payload.service_radius_km)
    if payload.service_cities is not None:
        profile_update["service_cities"] = list(payload.service_cities)

    if profile_update:
        profile_update["updated_at"] = datetime.now(timezone.utc)
        await db.executor_profiles.update_one(
            {"user_id": user_id},
            {"$set": profile_update},
            upsert=True,
        )
    if user_update:
        await db.users.update_one({"user_id": user_id}, {"$set": user_update})

    return {"ok": True, "user_id": user_id, "applied": profile_update}


@api_router.delete("/admin/categories/{category_id}")
async def delete_category(
    category_id: str,
    hard: bool = False,
    current_user: User = Depends(require_admin)
):
    """Admin deletes a category. Default: soft-delete (is_active=False). Pass ?hard=true to remove from DB."""
    existing = await db.categories.find_one({"category_id": category_id})
    if not existing:
        raise HTTPException(status_code=404, detail="Category not found")

    if hard:
        await db.categories.delete_one({"category_id": category_id})
        return {"message": "Category deleted", "category_id": category_id, "hard": True}

    await db.categories.update_one(
        {"category_id": category_id},
        {"$set": {"is_active": False, "updated_at": datetime.now(timezone.utc)}}
    )
    return {"message": "Category deactivated", "category_id": category_id, "hard": False}

# ==================== TASKER EARNINGS ENDPOINTS ====================

@api_router.get("/earnings")
async def get_my_earnings(current_user: User = Depends(get_current_user)):
    """Tasker gets their earnings summary"""
    if current_user.role != UserRole.PROVIDER:
        raise HTTPException(status_code=403, detail="Only taskers have earnings")

    # Get completed tasks
    pipeline = [
        {"$match": {"provider_id": current_user.user_id, "status": TaskStatus.PAID}},
        {"$group": {
            "_id": None,
            "total_earnings": {"$sum": "$final_price"},
            "total_tips": {"$sum": {"$ifNull": ["$tip_amount", 0]}},
            "total_jobs": {"$sum": 1},
            "total_hours": {"$sum": {"$ifNull": ["$actual_hours", 0]}}
        }}
    ]

    result = await db.tasks.aggregate(pipeline).to_list(1)

    # Get pending payouts
    pending = await db.tasks.find({
        "provider_id": current_user.user_id,
        "status": TaskStatus.COMPLETED_PENDING_PAYMENT
    }, {"_id": 0}).to_list(100)

    pending_amount = sum(t.get("final_price", 0) for t in pending)

    earnings = result[0] if result else {
        "total_earnings": 0,
        "total_tips": 0,
        "total_jobs": 0,
        "total_hours": 0
    }
    earnings["pending_amount"] = pending_amount
    earnings["_id"] = None

    return JSONResponse(content=clean_bson(earnings))

@api_router.get("/earnings/history")
async def get_earnings_history(
    limit: int = 50,
    current_user: User = Depends(get_current_user)
):
    """Get tasker's completed jobs history"""
    if current_user.role != UserRole.PROVIDER:
        raise HTTPException(status_code=403, detail="Only taskers have earnings")

    tasks = await db.tasks.find(
        {"provider_id": current_user.user_id, "status": {"$in": [TaskStatus.PAID, TaskStatus.COMPLETED_PENDING_PAYMENT]}},
        {"_id": 0}
    ).sort("completed_at", -1).limit(limit).to_list(limit)

    for task in tasks:
        client = await db.users.find_one({"user_id": task["client_id"]}, {"_id": 0, "password_hash": 0})
        task["client"] = client

    return tasks

# ==================== EARNINGS PDF REPORT ====================

@api_router.get("/earnings/report")
async def get_earnings_report(
    type: str = Query("monthly", regex="^(monthly|yearly|tax)$"),
    month: Optional[str] = None,  # 'YYYY-MM'
    year: Optional[str] = None,   # 'YYYY'
    current_user: User = Depends(get_current_user)
):
    """Generate PDF earnings report for executor.
    type=monthly: requires month (YYYY-MM). Lists paid tasks for that month.
    type=yearly: requires year (YYYY). Lists all paid tasks for that year, grouped by month.
    type=tax: same as yearly but includes a tax summary block (gross income, platform commission, net).
    """
    if current_user.role != UserRole.PROVIDER:
        raise HTTPException(status_code=403, detail="Only taskers can download earnings reports")

    from io import BytesIO
    from datetime import datetime as _dt
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib import colors
    from reportlab.lib.units import cm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import (
        SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak
    )

    # Register a Unicode-capable font (DejaVu or Liberation) for Ukrainian/Cyrillic chars
    font_name = "Helvetica"
    font_bold = "Helvetica-Bold"
    candidates = [
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        ("/usr/share/fonts/dejavu/DejaVuSans.ttf", "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf"),
        ("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
    ]
    for reg_path, bold_path in candidates:
        try:
            if os.path.exists(reg_path):
                pdfmetrics.registerFont(TTFont("UniFont", reg_path))
                font_name = "UniFont"
                if bold_path and os.path.exists(bold_path):
                    pdfmetrics.registerFont(TTFont("UniFont-Bold", bold_path))
                    font_bold = "UniFont-Bold"
                else:
                    font_bold = "UniFont"
                break
        except Exception:
            pass

    # Build date filter
    now = datetime.now(timezone.utc)
    if type == "monthly":
        if not month or not re.match(r"^\d{4}-\d{2}$", month):
            raise HTTPException(status_code=400, detail="Parameter 'month' must be YYYY-MM")
        y, m = int(month.split("-")[0]), int(month.split("-")[1])
        period_start = datetime(y, m, 1, tzinfo=timezone.utc)
        if m == 12:
            period_end = datetime(y + 1, 1, 1, tzinfo=timezone.utc)
        else:
            period_end = datetime(y, m + 1, 1, tzinfo=timezone.utc)
        period_label = f"{['January','February','March','April','May','June','July','August','September','October','November','December'][m-1]} {y}"
        filename = f"earnings_{month}.pdf"
    else:
        if not year or not re.match(r"^\d{4}$", year):
            year = str(now.year)
        y = int(year)
        period_start = datetime(y, 1, 1, tzinfo=timezone.utc)
        period_end = datetime(y + 1, 1, 1, tzinfo=timezone.utc)
        period_label = f"{y}"
        filename = f"{'tax' if type == 'tax' else 'earnings'}_{y}.pdf"

    # Fetch paid tasks for the period
    tasks = await db.tasks.find({
        "provider_id": current_user.user_id,
        "status": TaskStatus.PAID,
    }, {"_id": 0}).to_list(5000)

    def _to_dt(v):
        if not v:
            return None
        if isinstance(v, datetime):
            return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
        try:
            s = str(v)
            if s.endswith("Z"):
                s = s[:-1] + "+00:00"
            return datetime.fromisoformat(s)
        except Exception:
            return None

    filtered = []
    for t in tasks:
        dt = _to_dt(t.get("paid_at") or t.get("completed_at") or t.get("updated_at"))
        if dt and period_start <= dt < period_end:
            t["_dt"] = dt
            filtered.append(t)
    filtered.sort(key=lambda x: x["_dt"])

    # Aggregates
    total_gross = sum(float(t.get("final_price") or 0) for t in filtered)
    total_tips = sum(float(t.get("tip_amount") or 0) for t in filtered)
    total_commission = sum(float(t.get("commission_amount") or 0) for t in filtered)
    # provider_payout is what executor actually received (already excludes platform commission)
    total_net = sum(float(t.get("provider_payout") or t.get("final_price") or 0) for t in filtered)
    total_jobs = len(filtered)
    total_hours = sum(float(t.get("actual_hours") or 0) for t in filtered)

    # Build PDF
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4,
        leftMargin=1.6*cm, rightMargin=1.6*cm, topMargin=1.6*cm, bottomMargin=1.6*cm,
        title=f"Ono-Fix - {period_label}", author="Ono-Fix"
    )
    styles = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=styles["Heading1"], fontName=font_bold, fontSize=18, leading=22, textColor=colors.HexColor("#111827"))
    h2 = ParagraphStyle("h2", parent=styles["Heading2"], fontName=font_bold, fontSize=13, leading=16, textColor=colors.HexColor("#2563eb"))
    body = ParagraphStyle("body", parent=styles["Normal"], fontName=font_name, fontSize=10, leading=14, textColor=colors.HexColor("#374151"))
    small = ParagraphStyle("small", parent=styles["Normal"], fontName=font_name, fontSize=9, leading=12, textColor=colors.HexColor("#6b7280"))

    story = []

    title_map = {"monthly": "Earnings Report", "yearly": "Annual Earnings Report", "tax": "Tax Report"}
    story.append(Paragraph(title_map[type], h1))
    story.append(Paragraph(f"Period: <b>{period_label}</b>", body))
    story.append(Paragraph(f"Pro: <b>{current_user.name or current_user.email}</b>", body))
    story.append(Paragraph(f"Email: {current_user.email}", small))
    story.append(Paragraph(f"Generated: {now.strftime('%m/%d/%Y %I:%M %p UTC')}", small))
    story.append(Spacer(1, 0.5*cm))

    # Summary
    story.append(Paragraph("Summary", h2))
    summary_rows = [
        ["Tasks completed", str(total_jobs)],
        ["Total amount (gross)", f"${total_gross:.2f}"],
        ["Incl. tips", f"${total_tips:.2f}"],
        ["Platform commission", f"${total_commission:.2f}"],
        ["Net payout", f"${total_net:.2f}"],
        ["Hours worked", f"{total_hours:.1f}"],
    ]
    t_summary = Table(summary_rows, colWidths=[8*cm, 6*cm])
    t_summary.setStyle(TableStyle([
        ("FONTNAME", (0,0), (-1,-1), font_name),
        ("FONTSIZE", (0,0), (-1,-1), 10),
        ("TEXTCOLOR", (0,0), (0,-1), colors.HexColor("#6b7280")),
        ("TEXTCOLOR", (1,0), (1,-1), colors.HexColor("#111827")),
        ("FONTNAME", (1,0), (1,-1), font_bold),
        ("ALIGN", (1,0), (1,-1), "RIGHT"),
        ("BOTTOMPADDING", (0,0), (-1,-1), 6),
        ("LINEBELOW", (0,0), (-1,-2), 0.25, colors.HexColor("#e5e7eb")),
        ("BACKGROUND", (0,-1), (-1,-1), colors.HexColor("#f0fdf4")),
        ("TEXTCOLOR", (1,-1), (1,-1), colors.HexColor("#10b981")),
    ]))
    story.append(t_summary)
    story.append(Spacer(1, 0.6*cm))

    # Tax block (for type=tax)
    if type == "tax":
        story.append(Paragraph("Tax information", h2))
        story.append(Paragraph(
            "This report is intended for income reporting. The gross amount is the base for tax calculations. "
            "Check the exact rate and tax rules with the tax authority in your jurisdiction.",
            body
        ))
        tax_rows = [
            ["Gross income", f"${total_gross:.2f}"],
            ["Platform commission withheld", f"${total_commission:.2f}"],
            ["Actually received", f"${total_net:.2f}"],
        ]
        t_tax = Table(tax_rows, colWidths=[10*cm, 4*cm])
        t_tax.setStyle(TableStyle([
            ("FONTNAME", (0,0), (-1,-1), font_name),
            ("FONTSIZE", (0,0), (-1,-1), 10),
            ("FONTNAME", (1,0), (1,-1), font_bold),
            ("ALIGN", (1,0), (1,-1), "RIGHT"),
            ("BOX", (0,0), (-1,-1), 0.5, colors.HexColor("#cbd5e1")),
            ("INNERGRID", (0,0), (-1,-1), 0.25, colors.HexColor("#e5e7eb")),
            ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#eff6ff")),
            ("BOTTOMPADDING", (0,0), (-1,-1), 8),
            ("TOPPADDING", (0,0), (-1,-1), 8),
        ]))
        story.append(t_tax)
        story.append(Spacer(1, 0.6*cm))

    # Detail table
    story.append(Paragraph("Detailed task list", h2))
    if not filtered:
        story.append(Paragraph("No tasks found for the selected period.", body))
    else:
        header = ["Date", "Task", "Client", "Hrs", "Gross, $", "Net, $"]
        rows = [header]
        for t in filtered:
            client_doc = await db.users.find_one({"user_id": t.get("client_id")}, {"_id": 0, "name": 1, "email": 1})
            client_name = (client_doc or {}).get("name") or (client_doc or {}).get("email") or "—"
            rows.append([
                t["_dt"].strftime("%m/%d/%Y"),
                Paragraph((t.get("title") or "—")[:60], body),
                Paragraph(str(client_name)[:30], body),
                f"{float(t.get('actual_hours') or 0):.1f}",
                f"{float(t.get('final_price') or 0):.2f}",
                f"{float(t.get('provider_payout') or t.get('final_price') or 0):.2f}",
            ])
        t_detail = Table(rows, colWidths=[2.2*cm, 6.2*cm, 3.4*cm, 1.2*cm, 2.2*cm, 2.2*cm], repeatRows=1)
        t_detail.setStyle(TableStyle([
            ("FONTNAME", (0,0), (-1,-1), font_name),
            ("FONTNAME", (0,0), (-1,0), font_bold),
            ("FONTSIZE", (0,0), (-1,-1), 9),
            ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#2563eb")),
            ("TEXTCOLOR", (0,0), (-1,0), colors.white),
            ("ALIGN", (3,0), (-1,-1), "RIGHT"),
            ("VALIGN", (0,0), (-1,-1), "MIDDLE"),
            ("ROWBACKGROUNDS", (0,1), (-1,-1), [colors.white, colors.HexColor("#f9fafb")]),
            ("GRID", (0,0), (-1,-1), 0.25, colors.HexColor("#e5e7eb")),
            ("BOTTOMPADDING", (0,0), (-1,-1), 5),
            ("TOPPADDING", (0,0), (-1,-1), 5),
        ]))
        story.append(t_detail)

    story.append(Spacer(1, 0.8*cm))
    story.append(Paragraph(
        "This document was generated automatically by Ono-Fix. No signature is required.",
        small
    ))

    doc.build(story)
    buf.seek(0)

    headers = {
        "Content-Disposition": f'attachment; filename="{filename}"',
    }
    return StreamingResponse(buf, media_type="application/pdf", headers=headers)


# ==================== CLIENT TASK CREATION ====================

@api_router.post("/client/tasks")
async def client_create_task(
    title: str,
    description: str,
    category: ServiceCategory,
    address: str,
    scheduled_date: str,
    scheduled_time: str,
    estimated_hours: Optional[float] = None,
    photos: Optional[List[str]] = None,
    allow_offers: bool = False,
    latitude: Optional[float] = None,
    longitude: Optional[float] = None,
    current_user: User = Depends(get_current_user)
):
    """Client creates a new task"""
    if current_user.role != UserRole.CLIENT:
        raise HTTPException(status_code=403, detail="Only clients can create tasks")
    await _assert_not_payment_blocked(current_user)

    # Get settings for pricing
    settings = await db.settings.find_one({"setting_id": "app_settings"}, {"_id": 0})
    min_price = settings.get("minimum_task_price", 20.0) if settings else 20.0

    task_id = f"task_{uuid.uuid4().hex[:12]}"
    task = {
        "task_id": task_id,
        "client_id": current_user.user_id,
        "provider_id": None,
        "title": title,
        "description": description,
        "category": category,
        "status": TaskStatus.POSTED if not allow_offers else TaskStatus.OFFERING,
        "address": address,
        "latitude": latitude,
        "longitude": longitude,
        "scheduled_date": scheduled_date,
        "scheduled_time": scheduled_time,
        "estimated_hours": estimated_hours,
        "photos": photos,
        "allow_offers": allow_offers,
        "estimated_price": min_price,
        "created_at": datetime.now(timezone.utc),
        "updated_at": datetime.now(timezone.utc)
    }

    await db.tasks.insert_one(task)
    task.pop("_id", None)
    return task

@api_router.get("/client/tasks")
async def get_client_tasks(current_user: User = Depends(get_current_user)):
    """Client gets their tasks"""
    if current_user.role != UserRole.CLIENT:
        raise HTTPException(status_code=403, detail="Only clients can view their tasks")

    tasks = await db.tasks.find({"client_id": current_user.user_id}, {"_id": 0}).sort("created_at", -1).to_list(100)

    for task in tasks:
        if task.get("provider_id"):
            provider = await db.users.find_one({"user_id": task["provider_id"]}, {"_id": 0, "password_hash": 0})
            task["provider"] = provider
        # Get offers count if applicable
        if task.get("allow_offers"):
            task["offers"] = await db.offers.find(
                {"booking_id": task["task_id"], "status": OfferStatus.PENDING},
                {"_id": 0}
            ).to_list(50)

    return tasks

# ==================== TASKER TASK ENDPOINTS ====================

@api_router.get("/tasker/available-tasks")
async def get_available_tasks(
    category: Optional[ServiceCategory] = None,
    max_distance_km: Optional[float] = None,
    current_user: User = Depends(get_current_user)
):
    """Tasker gets available tasks they can accept"""
    if current_user.role != UserRole.PROVIDER:
        raise HTTPException(status_code=403, detail="Only taskers can view available tasks")

    result = []

    # 1. Tasks from tasks collection - only truly open tasks (posted/offering with no provider)
    task_query: dict = {
        "status": {"$in": ["posted", "offering"]},
        "$or": [{"provider_id": {"$exists": False}}, {"provider_id": None}, {"provider_id": ""}]
    }
    if category:
        task_query["category"] = category
    tasks_docs = await db.tasks.find(task_query, {"_id": 0}).sort("created_at", -1).to_list(100)
    for task in tasks_docs:
        client = await db.users.find_one({"user_id": task.get("client_id")}, {"_id": 0, "password_hash": 0})
        task["client"] = client
        existing_offer = await db.offers.find_one({
            "booking_id": task.get("task_id"),
            "tasker_id": current_user.user_id
        })
        task["my_offer"] = existing_offer
        task["source"] = "task"
        result.append(task)

    # 2. Bookings from bookings collection with status posted/offering (no provider assigned yet)
    booking_query: dict = {
        "status": {"$in": ["posted", "offering"]},
        "provider_id": {"$in": [None, ""]}
    }
    if category:
        booking_query["category"] = category
    bookings_docs = await db.bookings.find(booking_query, {"_id": 0}).sort("created_at", -1).to_list(100)
    existing_task_booking_ids = {t.get("booking_id") for t in tasks_docs}
    for bk in bookings_docs:
        if bk.get("booking_id") in existing_task_booking_ids:
            continue  # already included via tasks collection
        client = await db.users.find_one({"user_id": bk.get("client_id")}, {"_id": 0, "password_hash": 0})
        bk["client"] = client
        bk["task_id"] = bk["booking_id"]  # alias so frontend works
        bk["scheduled_date"] = bk.get("date", "")
        bk["scheduled_time"] = bk.get("time", "")
        bk["estimated_price"] = bk.get("total_price") or bk.get("estimated_price")
        bk["allow_offers"] = bk.get("allow_offers", True)
        bk["photos"] = bk.get("problem_photos") or []
        bk["my_offer"] = None
        bk["source"] = "booking"
        result.append(bk)

    return result

@api_router.post("/tasker/tasks/{task_id}/accept")
async def tasker_accept_task(task_id: str, current_user: User = Depends(get_current_user)):
    """Tasker accepts a direct task (not offer-based)"""
    if current_user.role != UserRole.PROVIDER:
        raise HTTPException(status_code=403, detail="Only taskers can accept tasks")

    task = await db.tasks.find_one({"task_id": task_id}, {"_id": 0})
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    if task["status"] != TaskStatus.ASSIGNED:
        raise HTTPException(status_code=400, detail="Task is not in assignable state")

    if task.get("provider_id") != current_user.user_id:
        raise HTTPException(status_code=403, detail="Task is not assigned to you")

    now = datetime.now(timezone.utc)
    await db.tasks.update_one(
        {"task_id": task_id},
        {"$set": {"status": TaskStatus.ASSIGNED, "accepted_at": now, "updated_at": now}}
    )
    if task.get("booking_id"):
        await db.bookings.update_one(
            {"booking_id": task["booking_id"]},
            {"$set": {"status": BookingStatus.ASSIGNED, "accepted_at": now}}
        )
    return {"message": "Task accepted"}

@api_router.post("/tasker/tasks/{task_id}/on-the-way")
async def tasker_on_the_way(task_id: str, current_user: User = Depends(get_current_user)):
    """Tasker marks they are on the way"""
    if current_user.role != UserRole.PROVIDER:
        raise HTTPException(status_code=403, detail="Only taskers")

    task = await db.tasks.find_one({"task_id": task_id}, {"_id": 0})
    if not task or task.get("provider_id") != current_user.user_id:
        raise HTTPException(status_code=403, detail="Access denied")

    now = datetime.now(timezone.utc)
    await db.tasks.update_one(
        {"task_id": task_id},
        {"$set": {"status": TaskStatus.ON_THE_WAY, "on_the_way_at": now, "updated_at": now}}
    )
    if task.get("booking_id"):
        await db.bookings.update_one(
            {"booking_id": task["booking_id"]},
            {"$set": {"status": BookingStatus.ON_THE_WAY, "on_the_way_at": now}}
        )
    return {"message": "Status updated: On the way"}

@api_router.post("/tasker/tasks/{task_id}/start")
async def tasker_start_task(task_id: str, current_user: User = Depends(get_current_user)):
    """Tasker starts working on task"""
    if current_user.role != UserRole.PROVIDER:
        raise HTTPException(status_code=403, detail="Only taskers")

    task = await db.tasks.find_one({"task_id": task_id}, {"_id": 0})
    if not task or task.get("provider_id") != current_user.user_id:
        raise HTTPException(status_code=403, detail="Access denied")

    if task["status"] not in [TaskStatus.HOLD_PLACED, TaskStatus.ON_THE_WAY, TaskStatus.ASSIGNED]:
        raise HTTPException(status_code=400, detail="Cannot start task in current status")

    now = datetime.now(timezone.utc)
    await db.tasks.update_one(
        {"task_id": task_id},
        {"$set": {
            "status": TaskStatus.STARTED,
            "started_at": now,
            "actual_start_time": now,
            "updated_at": now
        }}
    )
    if task.get("booking_id"):
        await db.bookings.update_one(
            {"booking_id": task["booking_id"]},
            {"$set": {"status": BookingStatus.STARTED, "started_at": now}}
        )
    return {"message": "Task started"}

@api_router.post("/tasker/tasks/{task_id}/complete")
async def tasker_complete_task(
    task_id: str,
    actual_hours: float,
    materials_cost: Optional[float] = None,
    completion_photos: Optional[List[str]] = None,
    provider_notes: Optional[str] = None,
    current_user: User = Depends(get_current_user)
):
    """Tasker completes task"""
    if current_user.role != UserRole.PROVIDER:
        raise HTTPException(status_code=403, detail="Only taskers")

    task = await db.tasks.find_one({"task_id": task_id}, {"_id": 0})
    if not task or task.get("provider_id") != current_user.user_id:
        raise HTTPException(status_code=403, detail="Access denied")

    if task["status"] != TaskStatus.STARTED:
        raise HTTPException(status_code=400, detail="Task must be started to complete")

    # Calculate final price
    hourly_rate = task.get("hourly_rate", 25.0)
    labor_cost = hourly_rate * actual_hours
    materials = materials_cost or 0
    final_price = labor_cost + materials

    # Apply platform fee
    settings = await db.settings.find_one({"setting_id": "app_settings"}, {"_id": 0})
    platform_fee = 0
    if settings and settings.get("apply_admin_commission"):
        platform_fee = final_price * (settings.get("admin_commission_percentage", 15) / 100)

    await db.tasks.update_one(
        {"task_id": task_id},
        {"$set": {
            "status": TaskStatus.COMPLETED_PENDING_PAYMENT,
            "actual_end_time": datetime.now(timezone.utc),
            "actual_hours": actual_hours,
            "materials_cost": materials_cost,
            "final_price": final_price,
            "platform_fee": platform_fee,
            "completion_photos": completion_photos,
            "provider_notes": provider_notes,
            "completed_at": datetime.now(timezone.utc),
            "updated_at": datetime.now(timezone.utc)
        }}
    )

    return {
        "message": "Task completed, pending client payment",
        "final_price": final_price,
        "platform_fee": platform_fee,
        "tasker_payout": final_price - platform_fee
    }

# ==================== ADMIN PASSWORD & USER MANAGEMENT ====================

class AdminResetPassword(BaseModel):
    new_password: str

@api_router.post("/admin/users/{user_id}/reset-password")
async def admin_reset_password(
    user_id: str,
    data: AdminResetPassword,
    current_user: User = Depends(require_admin)
):
    """Admin resets user password"""
    user = await db.users.find_one({"user_id": user_id})
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    new_hash = hash_password(data.new_password)
    await db.users.update_one(
        {"user_id": user_id},
        {"$set": {
            "password_hash": new_hash,
            "plain_password": data.new_password  # Store plain password for admin view
        }}
    )

    # Invalidate all sessions
    await db.user_sessions.delete_many({"user_id": user_id})

    return {"message": "Password reset successfully", "user_id": user_id}

@api_router.get("/admin/users/{user_id}/password")
async def admin_view_password(
    user_id: str,
    current_user: User = Depends(require_admin)
):
    """Admin views user password (plain text stored for admin purposes)"""
    user = await db.users.find_one({"user_id": user_id}, {"_id": 0})
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    return {
        "user_id": user_id,
        "email": user.get("email"),
        "password": user.get("plain_password", "Password not stored (legacy user)")
    }

# ==================== BOOKING REASSIGNMENT ====================

class ReassignBooking(BaseModel):
    new_provider_id: str
    notes: Optional[str] = None

@api_router.post("/admin/bookings/{booking_id}/reassign")
async def admin_reassign_booking(
    booking_id: str,
    data: ReassignBooking,
    current_user: User = Depends(require_admin)
):
    """Admin reassigns booking to a different provider"""
    booking = await db.bookings.find_one({"booking_id": booking_id}, {"_id": 0})
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")

    # Check new provider exists
    new_provider = await db.users.find_one({"user_id": data.new_provider_id, "role": "provider"})
    if not new_provider:
        raise HTTPException(status_code=404, detail="Provider not found")

    old_provider_id = booking.get("provider_id")

    # Update booking
    await db.bookings.update_one(
        {"booking_id": booking_id},
        {"$set": {
            "provider_id": data.new_provider_id,
            "status": BookingStatus.ASSIGNED,
            "updated_at": datetime.now(timezone.utc)
        }}
    )

    # Update or create task
    task = await db.tasks.find_one({"booking_id": booking_id})
    if task:
        await db.tasks.update_one(
            {"booking_id": booking_id},
            {"$set": {
                "provider_id": data.new_provider_id,
                "status": TaskStatus.ASSIGNED,
                "assigned_by": current_user.user_id,
                "assigned_at": datetime.now(timezone.utc),
                "notes": data.notes
            }}
        )

    # Send notification to new provider
    if new_provider.get("telegram_chat_id") and _pref_on(new_provider, "telegram"):
        service = await db.services.find_one({"service_id": booking.get("service_id")}, {"_id": 0})
        message = f"📋 *An order was reassigned to you!*\n\nService: {service['name'] if service else 'Service'}\nDate: {booking['date']} at {booking['time']}\nAddress: {booking['address']}"
        await send_telegram_notification(new_provider["telegram_chat_id"], message)

    return {
        "message": "Booking reassigned successfully",
        "booking_id": booking_id,
        "old_provider_id": old_provider_id,
        "new_provider_id": data.new_provider_id
    }

# ==================== ENHANCED SERVICES WITH GALLERY ====================

class ProjectGalleryItem(BaseModel):
    description: Optional[str] = None
    date: Optional[str] = None
    photos: List[str] = []  # base64 images
    price: Optional[float] = None

class ServiceCreateEnhanced(BaseModel):
    name: str
    category: ServiceCategory
    description: str
    price: float
    duration: int
    image: Optional[str] = None  # main photo base64
    gallery: Optional[List[ProjectGalleryItem]] = []  # project gallery
    available: bool = True

@api_router.post("/admin/services/enhanced")
async def create_service_enhanced(
    service_data: ServiceCreateEnhanced,
    current_user: User = Depends(require_admin)
):
    """Create service with main photo and project gallery"""
    service_id = f"service_{uuid.uuid4().hex[:12]}"

    service_dict = {
        "service_id": service_id,
        "name": service_data.name,
        "category": service_data.category,
        "description": service_data.description,
        "price": service_data.price,
        "duration": service_data.duration,
        "image": service_data.image,
        "gallery": [g.dict() for g in (service_data.gallery or [])],
        "available": service_data.available,
        "created_at": datetime.now(timezone.utc)
    }

    await db.services.insert_one(service_dict)

    # Return without _id
    service_dict.pop("_id", None)
    return service_dict

@api_router.put("/admin/services/{service_id}/enhanced")
async def update_service_enhanced(
    service_id: str,
    service_data: ServiceCreateEnhanced,
    current_user: User = Depends(require_admin)
):
    """Update service with main photo and project gallery"""
    service = await db.services.find_one({"service_id": service_id})
    if not service:
        raise HTTPException(status_code=404, detail="Service not found")

    update_dict = {
        "name": service_data.name,
        "category": service_data.category,
        "description": service_data.description,
        "price": service_data.price,
        "duration": service_data.duration,
        "image": service_data.image,
        "gallery": [g.dict() for g in (service_data.gallery or [])],
        "available": service_data.available,
        "updated_at": datetime.now(timezone.utc)
    }

    await db.services.update_one(
        {"service_id": service_id},
        {"$set": update_dict}
    )

    updated_service = await db.services.find_one({"service_id": service_id}, {"_id": 0})
    return updated_service

@api_router.post("/admin/services/{service_id}/gallery")
async def add_gallery_item(
    service_id: str,
    item: ProjectGalleryItem,
    current_user: User = Depends(require_admin)
):
    """Add item to service project gallery"""
    service = await db.services.find_one({"service_id": service_id})
    if not service:
        raise HTTPException(status_code=404, detail="Service not found")

    await db.services.update_one(
        {"service_id": service_id},
        {"$push": {"gallery": item.dict()}}
    )

    updated_service = await db.services.find_one({"service_id": service_id}, {"_id": 0})
    return updated_service

# ==================== PROVIDER STATISTICS & PROFILE ====================
# IMPORTANT: /provider/me/stats MUST be defined BEFORE /provider/{user_id}/stats
# so FastAPI does not capture "me" as a user_id path parameter.

@api_router.get("/provider/me/stats")
async def get_my_provider_stats(current_user: User = Depends(get_current_user)):
    """Get current provider's own statistics"""
    user_id = current_user.user_id
    profile = await db.executor_profiles.find_one({"user_id": user_id}, {"_id": 0})
    all_tasks = await db.tasks.find({
        "provider_id": user_id
    }, {"_id": 0}).to_list(1000)
    completed_tasks = [t for t in all_tasks if t.get("status") in ["completed_pending_payment", "paid"]]
    total_completed = len(completed_tasks)
    total_earnings = sum(t.get("final_price", 0) or 0 for t in completed_tasks)
    reviews = await db.reviews.find({"provider_id": user_id}, {"_id": 0}).to_list(100)
    avg_rating = round(sum(r["rating"] for r in reviews) / len(reviews), 2) if reviews else 5.0
    archived_tasks = [t for t in all_tasks if t.get("status") in ["cancelled_by_client", "cancelled_by_tasker", "paid"]]
    archived_tasks.sort(key=lambda t: t.get("created_at", ""), reverse=True)
    return JSONResponse(content=clean_bson({
        "user": {k: v for k, v in current_user.dict().items() if k != "password_hash"},
        "profile": profile,
        "stats": {
            "total_tasks": len(all_tasks),
            "total_completed_tasks": total_completed,
            "total_earnings": round(total_earnings, 2),
            "average_rating": avg_rating,
            "total_reviews": len(reviews)
        },
        "reviews": reviews[:10],
        "archived_tasks": archived_tasks[:20]
    }))

@api_router.get("/provider/{user_id}/stats")
async def get_provider_stats(user_id: str):
    """Get provider statistics: completed tasks, hours, earnings, reviews"""
    # Get user
    user = await db.users.find_one({"user_id": user_id, "role": "provider"}, {"_id": 0, "password_hash": 0})
    if not user:
        raise HTTPException(status_code=404, detail="Provider not found")

    # Get profile
    profile = await db.executor_profiles.find_one({"user_id": user_id}, {"_id": 0})

    # Get all tasks for this provider
    all_tasks = await db.tasks.find({
        "provider_id": user_id
    }, {"_id": 0}).to_list(1000)

    # Filter completed tasks
    completed_tasks = [t for t in all_tasks if t.get("status") in [TaskStatus.COMPLETED_PENDING_PAYMENT, TaskStatus.PAID]]

    # Calculate stats
    total_completed = len(completed_tasks)
    total_hours = sum(t.get("actual_hours", 0) or 0 for t in completed_tasks)
    total_earnings = sum(t.get("final_price", 0) or 0 for t in completed_tasks)

    # Get reviews
    reviews = await db.reviews.find({"provider_id": user_id}, {"_id": 0}).to_list(100)
    avg_rating = sum(r["rating"] for r in reviews) / len(reviews) if reviews else 0

    # Get archived tasks (cancelled or old completed)
    archived_tasks = [t for t in all_tasks if t.get("status") in [TaskStatus.CANCELLED_BY_CLIENT, TaskStatus.CANCELLED_BY_TASKER, TaskStatus.PAID]]
    archived_tasks.sort(key=lambda t: t.get("created_at", ""), reverse=True)

    return JSONResponse(content=clean_bson({
        "user": user,
        "profile": profile,
        "stats": {
            "total_tasks": len(all_tasks),
            "total_completed_tasks": total_completed,
            "total_hours_worked": round(total_hours, 1),
            "total_earnings": round(total_earnings, 2),
            "average_rating": round(avg_rating, 2),
            "total_reviews": len(reviews)
        },
        "reviews": reviews[:10],
        "archived_tasks": archived_tasks[:20]
    }))

# ==================== USER PROFILE PHOTO ====================

class ProfilePhotoUpdate(BaseModel):
    picture: str  # base64 image

@api_router.put("/users/profile/photo")
async def update_profile_photo(
    data: ProfilePhotoUpdate,
    request: Request,
    current_user: User = Depends(get_current_user)
):
    """Update user profile photo"""
    try:
        picture = await _store_data_uri(data.picture, f"avatars/{current_user.user_id}", _public_base(request))
    except Exception as e:
        logger.error("avatar upload failed: %s", e)
        raise HTTPException(status_code=502, detail="Photo upload failed, please try again")
    await db.users.update_one(
        {"user_id": current_user.user_id},
        {"$set": {"picture": picture}}
    )

    updated_user = await db.users.find_one({"user_id": current_user.user_id}, {"_id": 0, "password_hash": 0})
    return updated_user

# ==================== PAYMENT METHODS & SAVED ADDRESSES ====================

class PaymentMethodCreate(BaseModel):
    card_number: str
    expiry: str            # "MM/YY" or "MM/YYYY"
    card_holder: str
    type: Optional[str] = "card"


def _luhn_ok(num: str) -> bool:
    digits = [int(d) for d in num if d.isdigit()]
    if len(digits) < 12:
        return False
    checksum = 0
    parity = len(digits) % 2
    for i, d in enumerate(digits):
        if i % 2 == parity:
            d *= 2
            if d > 9:
                d -= 9
        checksum += d
    return checksum % 10 == 0


def _card_brand(num: str) -> str:
    n = "".join(ch for ch in num if ch.isdigit())
    if n.startswith("4"):
        return "Visa"
    if n[:2] in {"34", "37"}:
        return "Amex"
    if n[:2] in {str(x) for x in range(51, 56)} or (len(n) >= 4 and 2221 <= int(n[:4]) <= 2720):
        return "Mastercard"
    if n[:4] == "6011" or n[:2] == "65":
        return "Discover"
    return "Card"


def _parse_expiry(expiry: str) -> Tuple[int, int]:
    """Return (month, year4). Raises ValueError if invalid or in the past."""
    parts = expiry.replace(" ", "").split("/")
    if len(parts) != 2:
        raise ValueError("Invalid expiry format (MM/YY)")
    mm = int(parts[0])
    yy = int(parts[1])
    if yy < 100:
        yy += 2000
    if mm < 1 or mm > 12:
        raise ValueError("Invalid month in expiry date")
    now = datetime.now(timezone.utc)
    if (yy, mm) < (now.year, now.month):
        raise ValueError("The card has expired")
    return mm, yy


class SavedAddressCreate(BaseModel):
    label: Optional[str] = "Home"
    street: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    unit: Optional[str] = None
    zip: Optional[str] = None

@api_router.get("/users/payment-methods")
async def get_payment_methods(current_user: User = Depends(get_current_user)):
    """Get saved payment methods for current user"""
    user = await db.users.find_one({"user_id": current_user.user_id}, {"_id": 0, "payment_methods": 1})
    return user.get("payment_methods", [])

@api_router.post("/users/payment-methods")
async def add_payment_method(
    data: PaymentMethodCreate,
    current_user: User = Depends(get_current_user)
):
    """Validate a card (Luhn + expiry) and save it to the profile for later selection.
    For PCI safety we store ONLY brand, last4, expiry and holder — never the full PAN."""
    raw = "".join(ch for ch in (data.card_number or "") if ch.isdigit())
    if not _luhn_ok(raw):
        raise HTTPException(status_code=422, detail="Invalid card number")
    if not (data.card_holder or "").strip():
        raise HTTPException(status_code=422, detail="Enter the cardholder name")
    try:
        exp_month, exp_year = _parse_expiry(data.expiry)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    brand = _card_brand(raw)
    new_pm = {
        "id": str(uuid.uuid4()),
        "type": "card",
        "brand": brand,
        "last4": raw[-4:],
        "exp_month": exp_month,
        "exp_year": exp_year,
        "expiry": f"{exp_month:02d}/{str(exp_year)[-2:]}",
        "card_holder": data.card_holder.strip(),
        "card_number": f"•••• •••• •••• {raw[-4:]}",  # masked, for display only
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.users.update_one(
        {"user_id": current_user.user_id},
        {"$push": {"payment_methods": new_pm}}
    )
    return new_pm

@api_router.delete("/users/payment-methods/{pm_id}")
async def delete_payment_method(pm_id: str, current_user: User = Depends(get_current_user)):
    """Remove a payment method"""
    await db.users.update_one(
        {"user_id": current_user.user_id},
        {"$pull": {"payment_methods": {"id": pm_id}}}
    )
    return {"success": True}

@api_router.get("/users/saved-addresses")
async def get_saved_addresses(current_user: User = Depends(get_current_user)):
    """Get saved addresses for current user"""
    user = await db.users.find_one({"user_id": current_user.user_id}, {"_id": 0, "saved_addresses": 1})
    return user.get("saved_addresses", [])

@api_router.post("/users/saved-addresses")
async def add_saved_address(
    data: SavedAddressCreate,
    current_user: User = Depends(get_current_user)
):
    """Add a saved address to user profile"""
    new_addr = {
        "id": str(uuid.uuid4()),
        "label": data.label,
        "street": data.street,
        "city": data.city,
        "state": data.state,
        "unit": data.unit,
        "zip": data.zip
    }
    await db.users.update_one(
        {"user_id": current_user.user_id},
        {"$push": {"saved_addresses": new_addr}}
    )
    return new_addr

@api_router.delete("/users/saved-addresses/{addr_id}")
async def delete_saved_address(addr_id: str, current_user: User = Depends(get_current_user)):
    """Remove a saved address"""
    await db.users.update_one(
        {"user_id": current_user.user_id},
        {"$pull": {"saved_addresses": {"id": addr_id}}}
    )
    return {"success": True}

# ==================== PASSWORD RECOVERY ====================

import secrets
import string

def generate_temp_password(length=12):
    """Generate a random temporary password"""
    alphabet = string.ascii_letters + string.digits
    return ''.join(secrets.choice(alphabet) for _ in range(length))

class PasswordRecoveryRequest(BaseModel):
    email: EmailStr

class PasswordRecoveryVerify(BaseModel):
    email: EmailStr
    code: str
    new_password: str

@api_router.post("/auth/password-recovery/request")
async def request_password_recovery(data: PasswordRecoveryRequest):
    """Request password recovery - sends code via email/SMS"""
    user = await db.users.find_one({"email": data.email})
    if not user:
        # Don't reveal if user exists
        return {"message": "If the email exists, a recovery code has been sent."}

    # Generate 6-digit code
    code = ''.join(secrets.choice(string.digits) for _ in range(6))

    # Store recovery request
    await db.password_recovery.delete_many({"email": data.email})  # Remove old requests
    await db.password_recovery.insert_one({
        "email": data.email,
        "code": code,
        "created_at": datetime.now(timezone.utc),
        "expires_at": datetime.now(timezone.utc) + timedelta(minutes=15)
    })

    # Send the recovery code via email (and SMS fallback handled by _send_email config)
    logger.info(f"Password recovery code for {data.email}: {code}")
    user_name = user.get("name") or "there"
    asyncio.create_task(_send_email(
        data.email,
        "Ono-Fix — Password Reset Code",
        f"Hi {user_name},\n\nYour password reset code is: {code}\n\n"
        f"This code expires in 15 minutes. If you didn't request this, you can ignore this email.\n\n— Ono-Fix",
    ))

    return {
        "message": "If the email exists, a recovery code has been sent.",
    }

@api_router.post("/auth/password-recovery/verify")
async def verify_password_recovery(data: PasswordRecoveryVerify):
    """Verify recovery code and set new password"""
    recovery = await db.password_recovery.find_one({
        "email": data.email,
        "code": data.code
    })

    if not recovery:
        raise HTTPException(status_code=400, detail="Invalid or expired code")

    # Check expiry
    expires_at = recovery["expires_at"]
    if isinstance(expires_at, str):
        expires_at = datetime.fromisoformat(expires_at)
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)

    if expires_at < datetime.now(timezone.utc):
        await db.password_recovery.delete_one({"_id": recovery["_id"]})
        raise HTTPException(status_code=400, detail="Code expired")

    # Update password
    new_hash = hash_password(data.new_password)
    await db.users.update_one(
        {"email": data.email},
        {"$set": {"password_hash": new_hash}}
    )

    # Invalidate all sessions
    user = await db.users.find_one({"email": data.email})
    if user:
        await db.user_sessions.delete_many({"user_id": user["user_id"]})

    # Delete recovery request
    await db.password_recovery.delete_one({"_id": recovery["_id"]})

    return {"message": "Password updated successfully"}

# ==================== CLIENT BOOKING FROM SERVICES ====================

class ClientBookingCreate(BaseModel):
    service_id: str
    date: str
    time: str
    address: str
    city: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    notes: Optional[str] = None
    problem_description: Optional[str] = None
    problem_photos: Optional[List[str]] = None
    provider_id: Optional[str] = None
    provider_hourly_rate: Optional[float] = None
    urgency: Optional[str] = None
    total_price: Optional[float] = None

@api_router.post("/client/bookings")
async def client_create_booking(
    data: ClientBookingCreate,
    current_user: User = Depends(get_current_user)
):
    """Client creates booking from Services tab"""
    if current_user.role not in [UserRole.CLIENT, UserRole.ADMIN]:
        raise HTTPException(status_code=403, detail="Only clients can create bookings")
    await _assert_not_payment_blocked(current_user)

    # Get service
    service = await db.services.find_one({"service_id": data.service_id}, {"_id": 0})
    if not service:
        raise HTTPException(status_code=404, detail="Service not found")

    booking_id = f"booking_{uuid.uuid4().hex[:12]}"

    # Apply per-category commission markup. The executor's rate stays the
    # same (service.price); client_total = service.price * (1 + commission/100)
    executor_rate = float(data.provider_hourly_rate or service.get("price") or 0)
    pricing = await compute_client_pricing(executor_rate, service.get("category"))

    # If frontend already passed a total_price (e.g. pre-computed), prefer it
    # only when it matches our computed client_total within rounding; otherwise
    # the backend is the source of truth to prevent client-side tampering.
    client_total = pricing["client_total"]

    booking = {
        "booking_id": booking_id,
        "client_id": current_user.user_id,
        "service_id": data.service_id,
        "category": service.get("category"),
        "title": service.get("name"),
        "description": data.problem_description or service.get("description", ""),
        "date": data.date,
        "time": data.time,
        "address": data.address,
        "latitude": data.latitude,
        "longitude": data.longitude,
        "notes": data.notes,
        "problem_description": data.problem_description,
        "problem_photos": data.problem_photos,
        "status": BookingStatus.PENDING_ACCEPTANCE if data.provider_id else BookingStatus.DRAFT,
        "estimated_price": service.get("price"),
        "total_price": client_total,
        # Pricing breakdown snapshot (so changes to category commission later
        # don't retroactively alter past bookings)
        "executor_rate": pricing["executor_rate"],
        "commission_rate_snapshot": pricing["commission_rate"],
        "commission_amount": pricing["commission_amount"],
        "platform_take": pricing["platform_take"],
        "executor_take": pricing["executor_take"],
        "provider_id": data.provider_id,
        "provider_hourly_rate": data.provider_hourly_rate,
        "created_at": datetime.now(timezone.utc),
        "updated_at": datetime.now(timezone.utc)
    }

    await db.bookings.insert_one(booking)
    booking.pop("_id", None)

    # If client pre-selected a provider — auto-create task and notify
    if data.provider_id:
        task_id = f"task_{uuid.uuid4().hex[:12]}"
        task_doc = {
            "task_id": task_id,
            "booking_id": booking_id,
            "client_id": current_user.user_id,
            "provider_id": data.provider_id,
            "title": service.get("name", "Service Request"),
            "description": data.problem_description or service.get("description", ""),
            "address": data.address,
            "date": data.date,
            "time": data.time,
            "status": TaskStatus.PENDING_ACCEPTANCE,
            "provider_hourly_rate": data.provider_hourly_rate,
            "total_price": client_total,
            "executor_take": pricing["executor_take"],
            "platform_take": pricing["platform_take"],
            "commission_rate_snapshot": pricing["commission_rate"],
            "photos": data.problem_photos or [],
            "scheduled_date": data.date,
            "scheduled_time": data.time,
            "created_at": datetime.now(timezone.utc),
        }
        await db.tasks.insert_one(task_doc)

        # Send notification to provider
        provider = await db.users.find_one({"user_id": data.provider_id}, {"_id": 0})
        if provider and provider.get("telegram_chat_id") and _pref_on(provider, "telegram"):
            message = f"📋 *New task!*\n\nService: {service.get('name', 'Service')}\nDate: {data.date} at {data.time}\nAddress: {data.address}\nYour rate: ${pricing['executor_take']}"
            await send_telegram_notification(provider["telegram_chat_id"], message)

        booking["task_id"] = task_id

    return booking

class ClientBookingUpdate(BaseModel):
    date: Optional[str] = None
    time: Optional[str] = None
    address: Optional[str] = None
    notes: Optional[str] = None
    problem_description: Optional[str] = None
    problem_photos: Optional[List[str]] = None

@api_router.put("/client/bookings/{booking_id}")
async def client_update_booking(
    booking_id: str,
    data: ClientBookingUpdate,
    current_user: User = Depends(get_current_user)
):
    """Client updates booking before provider accepts"""
    booking = await db.bookings.find_one({"booking_id": booking_id}, {"_id": 0})
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")

    if booking["client_id"] != current_user.user_id and current_user.role != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Access denied")

    # Can only edit before acceptance
    if booking["status"] not in [BookingStatus.DRAFT, BookingStatus.POSTED, BookingStatus.OFFERING]:
        raise HTTPException(status_code=400, detail="Cannot edit booking after provider accepted")

    update_dict = data.dict(exclude_unset=True)
    if update_dict:
        update_dict["updated_at"] = datetime.now(timezone.utc)
        await db.bookings.update_one(
            {"booking_id": booking_id},
            {"$set": update_dict}
        )

    updated_booking = await db.bookings.find_one({"booking_id": booking_id}, {"_id": 0})
    return updated_booking

@api_router.post("/client/bookings/{booking_id}/submit")
async def client_submit_booking(
    booking_id: str,
    current_user: User = Depends(get_current_user)
):
    """Client submits draft booking for processing"""
    booking = await db.bookings.find_one({"booking_id": booking_id}, {"_id": 0})
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")

    if booking["client_id"] != current_user.user_id:
        raise HTTPException(status_code=403, detail="Access denied")

    if booking["status"] != BookingStatus.DRAFT:
        raise HTTPException(status_code=400, detail="Booking already submitted")

    await db.bookings.update_one(
        {"booking_id": booking_id},
        {"$set": {
            "status": BookingStatus.POSTED,
            "updated_at": datetime.now(timezone.utc)
        }}
    )

    return {"message": "Booking submitted", "status": BookingStatus.POSTED}

# ==================== COMMISSION SYSTEM ENDPOINTS ====================

async def compute_client_pricing(executor_rate: float, category_id: Optional[str] = None) -> Dict[str, Any]:
    """Apply the category's commission as a percentage of the client's total.

    Business rules (admin spec, Variant B):
      • Executor sets their own price X (their net earnings, what they receive).
      • Admin sets commission_rate (%) per category.
      • commission_rate is the SHARE OF THE CLIENT TOTAL that goes to the
        platform — so for 50% commission, platform and executor each receive
        half of what the client paid.
      • client_total = executor_rate / (1 - commission_rate/100)
      • For 50%: executor=20, client=40, platform=20.
      • For 15%: executor=20, client=23.53, platform=3.53.
      • commission_rate of 100% would divide by zero; capped at 99%.
    """
    try:
        rate = float(executor_rate or 0)
    except Exception:
        rate = 0.0

    commission_rate = None
    category_doc = None
    if category_id:
        category_doc = await db.categories.find_one(
            {"category_id": category_id},
            {"_id": 0, "commission_rate": 1, "name": 1}
        )
        if category_doc and category_doc.get("commission_rate") is not None:
            commission_rate = float(category_doc["commission_rate"])

    # No per-category rate configured → fall back to the admin's global commission.
    if commission_rate is None:
        try:
            settings = await get_settings()
            admin_rate = getattr(settings, "admin_commission_percentage", None)
            if admin_rate is None and isinstance(settings, dict):
                admin_rate = settings.get("admin_commission_percentage")
            commission_rate = float(admin_rate or 0)
        except Exception:
            commission_rate = 0.0

    if commission_rate >= 100:
        commission_rate = 99.0  # cap to avoid div-by-zero
    if commission_rate < 0:
        commission_rate = 0.0

    if commission_rate > 0 and rate > 0:
        client_total = round(rate / (1 - commission_rate / 100.0), 2)
    else:
        client_total = round(rate, 2)
    commission_amount = round(client_total - rate, 2)

    return {
        "executor_rate": round(rate, 2),
        "commission_rate": round(commission_rate, 2),
        "commission_amount": commission_amount,
        "client_total": client_total,
        "executor_take": round(rate, 2),
        "platform_take": commission_amount,
        "category_id": category_id,
        "category_name": category_doc.get("name") if category_doc else None,
    }


async def _apply_client_pricing_to_profile(profile: Dict[str, Any]) -> Dict[str, Any]:
    """Return a copy of the executor profile with all rates marked up to the
    CLIENT-facing price (executor net rate + platform commission). Per-skill
    rates use that skill's category commission; the top-level hourly_rate uses
    the global/default commission. The raw net rate is preserved alongside."""
    p = dict(profile)
    skills = p.get("skills")
    if isinstance(skills, list):
        new_skills = []
        for s in skills:
            if isinstance(s, dict) and s.get("hourly_rate"):
                pricing = await compute_client_pricing(float(s["hourly_rate"]), s.get("category_id"))
                s = dict(s)
                s["provider_hourly_rate"] = pricing["executor_rate"]
                s["hourly_rate"] = pricing["client_total"]
                s["commission_rate"] = pricing["commission_rate"]
            new_skills.append(s)
        p["skills"] = new_skills
    if p.get("hourly_rate"):
        top = await compute_client_pricing(float(p["hourly_rate"]), None)
        p["provider_hourly_rate"] = top["executor_rate"]
        p["hourly_rate"] = top["client_total"]
    return p


@api_router.get("/pricing-preview")
async def pricing_preview(executor_rate: float, category_id: Optional[str] = None):
    """Public price-preview endpoint.

    Returns the marked-up client total and the platform/executor split based on
    the category's commission_rate. Used by the booking flow on the frontend
    so the client sees the final amount they will be charged.
    """
    return await compute_client_pricing(executor_rate, category_id)


# ==================== TASK ACCEPT / DECLINE (provider workflow) ============

async def _update_booking_and_task_status(booking_id: str, new_status: str, extra: Dict[str, Any] = None):
    """Helper: update both the booking and matching task with same status + timestamp."""
    update = {"status": new_status, "updated_at": datetime.now(timezone.utc)}
    if extra:
        update.update(extra)
    await db.bookings.update_one({"booking_id": booking_id}, {"$set": update})
    await db.tasks.update_one({"booking_id": booking_id}, {"$set": update})


@api_router.post("/bookings/{booking_id}/accept")
async def provider_accept_booking(booking_id: str, current_user: User = Depends(get_current_user)):
    """Provider accepts a pending booking. Sets status -> ASSIGNED."""
    if current_user.role != "provider":
        raise HTTPException(status_code=403, detail="Only providers can accept bookings")
    booking = await db.bookings.find_one({"booking_id": booking_id}, {"_id": 0})
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    if booking.get("provider_id") != current_user.user_id:
        raise HTTPException(status_code=403, detail="This booking is not assigned to you")
    if booking.get("status") not in (BookingStatus.PENDING_ACCEPTANCE.value, "pending_acceptance"):
        raise HTTPException(status_code=400, detail=f"Cannot accept from status {booking.get('status')}")
    await _update_booking_and_task_status(booking_id, BookingStatus.ASSIGNED.value, {"accepted_at": datetime.now(timezone.utc)})
    return {"ok": True, "booking_id": booking_id, "status": "assigned"}


@api_router.post("/bookings/{booking_id}/decline")
async def provider_decline_booking(
    booking_id: str,
    reason: Optional[str] = None,
    current_user: User = Depends(get_current_user),
):
    """Provider declines a pending booking. Sets status -> DECLINED + clears provider_id so client can reassign."""
    if current_user.role != "provider":
        raise HTTPException(status_code=403, detail="Only providers can decline bookings")
    booking = await db.bookings.find_one({"booking_id": booking_id}, {"_id": 0})
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    if booking.get("provider_id") != current_user.user_id:
        raise HTTPException(status_code=403, detail="This booking is not assigned to you")
    extra = {
        "declined_at": datetime.now(timezone.utc),
        "declined_by": current_user.user_id,
        "decline_reason": reason,
        "previous_provider_id": current_user.user_id,
        "provider_id": None,  # free the booking up
    }
    await _update_booking_and_task_status(booking_id, BookingStatus.DECLINED.value, extra)
    return {"ok": True, "booking_id": booking_id, "status": "declined"}


@api_router.post("/bookings/{booking_id}/en-route")
async def provider_mark_en_route(booking_id: str, current_user: User = Depends(get_current_user)):
    """Provider marks themselves as on the way. Requires status=ASSIGNED."""
    if current_user.role != "provider":
        raise HTTPException(status_code=403, detail="Only providers")
    booking = await db.bookings.find_one({"booking_id": booking_id}, {"_id": 0})
    if not booking or booking.get("provider_id") != current_user.user_id:
        raise HTTPException(status_code=404, detail="Booking not found")
    if booking.get("status") not in (BookingStatus.ASSIGNED.value, "assigned"):
        raise HTTPException(status_code=400, detail=f"Cannot mark en-route from status {booking.get('status')}")
    await _update_booking_and_task_status(booking_id, BookingStatus.ON_THE_WAY.value)
    return {"ok": True, "booking_id": booking_id, "status": "on_the_way"}


@api_router.post("/bookings/{booking_id}/start")
async def provider_start_work(booking_id: str, current_user: User = Depends(get_current_user)):
    """Provider starts the work. Requires status=ON_THE_WAY (or ASSIGNED)."""
    if current_user.role != "provider":
        raise HTTPException(status_code=403, detail="Only providers")
    booking = await db.bookings.find_one({"booking_id": booking_id}, {"_id": 0})
    if not booking or booking.get("provider_id") != current_user.user_id:
        raise HTTPException(status_code=404, detail="Booking not found")
    if booking.get("status") not in (BookingStatus.ON_THE_WAY.value, BookingStatus.ASSIGNED.value, "on_the_way", "assigned"):
        raise HTTPException(status_code=400, detail=f"Cannot start from status {booking.get('status')}")
    await _update_booking_and_task_status(booking_id, BookingStatus.STARTED.value, {"started_at": datetime.now(timezone.utc)})
    return {"ok": True, "booking_id": booking_id, "status": "started"}


@api_router.post("/bookings/{booking_id}/complete")
async def provider_complete_work(booking_id: str, current_user: User = Depends(get_current_user)):
    """Provider marks the work as completed."""
    if current_user.role != "provider":
        raise HTTPException(status_code=403, detail="Only providers")
    booking = await db.bookings.find_one({"booking_id": booking_id}, {"_id": 0})
    if not booking or booking.get("provider_id") != current_user.user_id:
        raise HTTPException(status_code=404, detail="Booking not found")
    if booking.get("status") not in (BookingStatus.STARTED.value, "started"):
        raise HTTPException(status_code=400, detail=f"Cannot complete from status {booking.get('status')}")
    await _update_booking_and_task_status(booking_id, BookingStatus.COMPLETED_PENDING_PAYMENT.value, {"completed_at": datetime.now(timezone.utc)})
    return {"ok": True, "booking_id": booking_id, "status": "completed_pending_payment"}


# ==================== ADMIN INTEGRATION-KEYS ROUTES ========================

class IntegrationKeysUpdate(BaseModel):
    sendgrid_api_key: Optional[str] = None
    sendgrid_from_email: Optional[str] = None
    resend_api_key: Optional[str] = None
    resend_from_email: Optional[str] = None
    email_provider: Optional[str] = None  # "resend" (default) or "sendgrid"
    stripe_secret_key: Optional[str] = None
    stripe_publishable_key: Optional[str] = None
    stripe_webhook_secret: Optional[str] = None
    stripe_currency: Optional[str] = None  # uah, usd, eur — default uah
    # Support / Help center
    support_email: Optional[str] = None  # where contact-form submissions are emailed
    support_phone: Optional[str] = None  # shown on the help page
    # Alternative payment methods — admin enables/disables + platform recipient details
    enable_stripe_method: Optional[bool] = None
    enable_paypal: Optional[bool] = None
    enable_zelle: Optional[bool] = None
    enable_venmo: Optional[bool] = None
    paypal_platform_email: Optional[str] = None
    zelle_platform_handle: Optional[str] = None   # email or phone
    venmo_platform_handle: Optional[str] = None   # username
    paypal_auto_split: Optional[bool] = None  # if True, backend tries Payouts API after charge
    # Direct bank/card transfer — client sends to 2 cards manually
    enable_bank_transfer: Optional[bool] = None
    bank_platform_details: Optional[str] = None  # free-form (card number / bank / IBAN of platform)
    # Who pays the platform commission (default 'client' — added on top)
    commission_paid_by: Optional[str] = None  # "client" or "executor"
    # Finix (US marketplace — split payments + Apple/Google Pay). Admin toggles on/off.
    enable_finix: Optional[bool] = None
    finix_api_username: Optional[str] = None
    finix_api_password: Optional[str] = None  # secret
    finix_application_id: Optional[str] = None      # APxxxx
    finix_platform_merchant_id: Optional[str] = None  # MUxxxx (also used client-side for Google Pay)
    finix_platform_identity_id: Optional[str] = None  # IDxxxx (platform's own identity)
    finix_environment: Optional[str] = None  # "sandbox" (default) or "live"
    # Giftbit (digital gift cards for the loyalty rewards program). Admin toggles on/off.
    enable_giftbit: Optional[bool] = None
    giftbit_api_key: Optional[str] = None  # secret Bearer token
    giftbit_environment: Optional[str] = None  # "testbed" (default) or "production"
    giftbit_default_brand: Optional[str] = None  # optional preferred brand_code (e.g. "amazonus")
    twilio_account_sid: Optional[str] = None
    twilio_auth_token: Optional[str] = None
    twilio_from_phone: Optional[str] = None
    plivo_auth_id: Optional[str] = None
    plivo_auth_token: Optional[str] = None
    plivo_src: Optional[str] = None
    # Infobip SMS (default provider). Requires the account-specific base URL.
    sms_provider: Optional[str] = None  # "infobip" (default) or "plivo"
    infobip_base_url: Optional[str] = None  # e.g. https://xxxxx.api.infobip.com
    infobip_api_key: Optional[str] = None   # secret; used as "Authorization: App <key>"
    infobip_sender: Optional[str] = None     # numeric/alphanumeric sender
    vapid_public_key: Optional[str] = None
    vapid_private_key: Optional[str] = None
    vapid_subject_email: Optional[str] = None
    telegram_bot_token: Optional[str] = None
    telegram_bot_username: Optional[str] = None
    telegram_admin_chat_id: Optional[str] = None
    telegram_webhook_secret: Optional[str] = None
    # admin-controlled feature toggles
    enable_email_notifications: Optional[bool] = None
    enable_sms_notifications: Optional[bool] = None
    enable_push_notifications: Optional[bool] = None
    enable_telegram_notifications: Optional[bool] = None
    enable_stripe_payments: Optional[bool] = None


def _mask(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    if len(value) <= 8:
        return "•" * len(value)
    return value[:4] + "•" * 8 + value[-4:]


# ==================== PAYMENT METHODS (multi-channel) ====================

@api_router.get("/payments/methods")
async def list_payment_methods():
    """Public — returns which payment methods are enabled by admin and how they work.
    Frontend uses this to render the client's payment options."""
    keys = await _get_integration_keys()
    stripe_secret_present = bool(keys.get("stripe_secret_key"))

    methods = []
    # Stripe is intentionally HIDDEN from the client's payment options (per request).
    # (Kept behind a disabled flag so it can be re-enabled later without rewrites.)
    SHOW_STRIPE_TO_CLIENT = False
    stripe_enabled = keys.get("enable_stripe_payments")
    if stripe_enabled is None:
        stripe_enabled = keys.get("enable_stripe_method")  # backward compat
    if SHOW_STRIPE_TO_CLIENT and stripe_secret_present and bool(stripe_enabled):
        methods.append({
            "id": "stripe",
            "label": "Card (Stripe)",
            "icon": "card",
            "mode": "auto",
            "auto_split": True,
            "platform_handle": None,
            "configured": True,
        })
    # PayPal / Zelle / Venmo — always return when enabled; mark not-configured if
    # admin forgot to enter the platform handle. Frontend will display warning then.
    if keys.get("enable_paypal"):
        methods.append({
            "id": "paypal",
            "label": "PayPal",
            "icon": "logo-paypal",
            "mode": "manual",
            "auto_split": False,
            "platform_handle": keys.get("paypal_platform_email"),
            "configured": bool(keys.get("paypal_platform_email")),
        })
    if keys.get("enable_zelle"):
        methods.append({
            "id": "zelle",
            "label": "Zelle",
            "icon": "flash",
            "mode": "manual",
            "auto_split": False,
            "platform_handle": keys.get("zelle_platform_handle"),
            "configured": bool(keys.get("zelle_platform_handle")),
        })
    if keys.get("enable_venmo"):
        methods.append({
            "id": "venmo",
            "label": "Venmo",
            "icon": "logo-venmo",
            "mode": "manual",
            "auto_split": False,
            "platform_handle": keys.get("venmo_platform_handle"),
            "configured": bool(keys.get("venmo_platform_handle")),
        })
    if keys.get("enable_bank_transfer"):
        methods.append({
            "id": "bank_transfer",
            "label": "Card / bank transfer",
            "icon": "wallet",
            "mode": "manual",
            "auto_split": False,
            "platform_handle": keys.get("bank_platform_details"),
            "configured": bool(keys.get("bank_platform_details")),
        })
    # Finix — US marketplace gateway with automatic split + Apple/Google Pay.
    if keys.get("enable_finix"):
        finix_ready = bool(
            keys.get("finix_api_username") and keys.get("finix_api_password")
            and keys.get("finix_application_id") and keys.get("finix_platform_merchant_id")
        )
        methods.append({
            "id": "finix",
            "label": "Card / Apple Pay / Google Pay (Finix)",
            "icon": "card",
            "mode": "auto",
            "auto_split": True,
            "platform_handle": None,
            "configured": finix_ready,
            "application_id": keys.get("finix_application_id"),
            "environment": (keys.get("finix_environment") or "sandbox"),
        })
    return {"methods": methods}


@api_router.get("/payments/manual-instructions")
async def get_manual_instructions(
    booking_id: str,
    method: str,
    current_user: User = Depends(get_current_user),
):
    """Returns the split details + recipient handles a client needs to send money to.
    Used for non-gateway methods (paypal/zelle/venmo)."""
    booking = await db.bookings.find_one({"booking_id": booking_id}, {"_id": 0})
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    if booking["client_id"] != current_user.user_id:
        raise HTTPException(status_code=403, detail="Access denied")

    keys = await _get_integration_keys()
    if method not in ("paypal", "zelle", "venmo", "bank_transfer"):
        raise HTTPException(status_code=422, detail="Method must be paypal/zelle/venmo/bank_transfer")
    if not keys.get(f"enable_{method}"):
        raise HTTPException(status_code=503, detail="This method is disabled by the admin")

    platform_handle = keys.get({
        "paypal": "paypal_platform_email",
        "zelle": "zelle_platform_handle",
        "venmo": "venmo_platform_handle",
        "bank_transfer": "bank_platform_details",
    }[method])
    if not platform_handle:
        raise HTTPException(status_code=503, detail="The admin has not set up details for this method")

    amount = float(booking.get("total_price") or 0)
    platform_take = float(booking.get("platform_take") or 0)
    executor_take = float(booking.get("executor_take") or 0)
    commission_rate_snapshot = booking.get("commission_rate_snapshot")

    # If the linked task has been COMPLETED, its final_price / provider_payout /
    # platform_fee reflect the ACTUAL work (actual hours + materials + commission).
    # These are authoritative — use them instead of the booking-time estimate.
    task_doc = await db.tasks.find_one(
        {"booking_id": booking_id},
        {"_id": 0, "final_price": 1, "provider_payout": 1, "platform_fee": 1, "commission_rate_snapshot": 1},
    )
    used_completion = False
    if task_doc and float(task_doc.get("final_price") or 0) > 0 and float(task_doc.get("provider_payout") or 0) > 0:
        amount = float(task_doc["final_price"])
        executor_take = float(task_doc["provider_payout"])
        platform_take = float(task_doc.get("platform_fee") or 0)
        if task_doc.get("commission_rate_snapshot") is not None:
            commission_rate_snapshot = task_doc.get("commission_rate_snapshot")
        used_completion = True

    # Fallback: if the split is missing/zero on this booking (older bookings,
    # legacy data, or commission not applied at creation time), recompute it
    # NOW from the category's current commission rate. The executor's set price
    # is treated as authoritative; commission is added ON TOP of it.
    if not used_completion and (platform_take <= 0 or executor_take <= 0):
        # Determine executor's set price (in priority order)
        executor_rate = (
            float(booking.get("executor_rate") or 0)
            or float(booking.get("provider_hourly_rate") or 0)
            or float(booking.get("estimated_price") or 0)
            or amount
        )
        category_id = booking.get("category")
        pricing = await compute_client_pricing(executor_rate, category_id)
        client_total = pricing["client_total"]
        platform_take = pricing["platform_take"]
        executor_take = pricing["executor_take"]
        amount = client_total  # client must pay marked-up total
        commission_rate_snapshot = pricing["commission_rate"]

        # Persist back so subsequent reads stay consistent
        try:
            await db.bookings.update_one(
                {"booking_id": booking_id},
                {"$set": {
                    "total_price": client_total,
                    "executor_rate": pricing["executor_rate"],
                    "commission_rate_snapshot": pricing["commission_rate"],
                    "commission_amount": pricing["commission_amount"],
                    "platform_take": platform_take,
                    "executor_take": executor_take,
                }}
            )
            # Mirror to linked task (if exists) so executor / payouts see correct numbers
            await db.tasks.update_many(
                {"booking_id": booking_id},
                {"$set": {
                    "total_price": client_total,
                    "executor_take": executor_take,
                    "platform_take": platform_take,
                    "commission_rate_snapshot": pricing["commission_rate"],
                }}
            )
        except Exception as _e:
            logging.warning(f"manual-instructions: failed to backfill booking split: {_e}")

    # Look up executor's contact for this method
    provider_id = booking.get("provider_id")
    provider_handle = None
    if provider_id:
        if method == "bank_transfer":
            # Pull from saved payout_accounts (card or bank), prefer default
            pa = await db.payout_accounts.find_one(
                {"user_id": provider_id, "is_default": True}, {"_id": 0}
            ) or await db.payout_accounts.find_one({"user_id": provider_id}, {"_id": 0})
            if pa:
                if pa.get("account_type") == "card":
                    provider_handle = f"{(pa.get('card_brand') or 'CARD').upper()} •••• {pa.get('card_last4', '????')} — {pa.get('account_holder_name','')}"
                else:
                    provider_handle = f"{pa.get('bank_name') or 'Bank'} routing {pa.get('routing_number','?')} acct •••• {pa.get('account_number_last4', '????')} — {pa.get('account_holder_name','')}"
        else:
            prov = await db.users.find_one({"user_id": provider_id}, {"_id": 0, "payout_name": 1, "name": 1, "paypal_email": 1, "zelle_handle": 1, "venmo_handle": 1}) or {}
            provider_handle = prov.get({
                "paypal": "paypal_email",
                "zelle": "zelle_handle",
                "venmo": "venmo_handle",
            }[method])
            payout_name = prov.get("payout_name") or prov.get("name")
            if provider_handle and payout_name:
                provider_handle = f"{provider_handle} — {payout_name}"

    currency = (keys.get("stripe_currency") or "usd").upper()

    instructions = {
        "method": method,
        "booking_id": booking_id,
        "currency": currency,
        "total": round(amount, 2),
        "commission_rate": float(commission_rate_snapshot) if commission_rate_snapshot is not None else None,
        "splits": [
            {
                "to": "platform",
                "label": "Ono-Fix (platform)",
                "amount": round(platform_take, 2),
                "handle": platform_handle,
            },
            {
                "to": "executor",
                "label": "Pro",
                "amount": round(executor_take, 2),
                "handle": provider_handle or "(the pro has not provided their account yet)",
                "missing_handle": not provider_handle,
            },
        ],
        "note": "Send both amounts to the respective recipients in the " + method.upper() + " app, then tap \"I sent it\".",
    }
    return instructions


@api_router.post("/payments/manual-confirm")
async def confirm_manual_payment(
    payload: Dict[str, Any] = Body(...),
    current_user: User = Depends(get_current_user),
):
    """Client marks they have sent manual payment (zelle/venmo/paypal). Creates a
    pending payment transaction; admin verifies + marks the booking paid manually."""
    booking_id = payload.get("booking_id")
    method = payload.get("method")
    if not booking_id or method not in ("paypal", "zelle", "venmo", "bank_transfer"):
        raise HTTPException(status_code=422, detail="booking_id + method required")
    booking = await db.bookings.find_one({"booking_id": booking_id}, {"_id": 0})
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    if booking["client_id"] != current_user.user_id:
        raise HTTPException(status_code=403, detail="Access denied")

    # Optional tip amount the client decided to include for the executor
    try:
        tip_amount = float(payload.get("tip_amount") or 0)
        if tip_amount < 0:
            tip_amount = 0.0
    except (TypeError, ValueError):
        tip_amount = 0.0

    base_total = float(booking.get("total_price") or 0)
    total_with_tip = round(base_total + tip_amount, 2)

    txn_id = f"txn_{uuid.uuid4().hex[:12]}"
    txn = {
        "transaction_id": txn_id,
        "booking_id": booking_id,
        "user_id": current_user.user_id,
        "amount": total_with_tip,
        "currency": "usd",
        "payment_method": method,
        "payment_status": "pending_verification",
        "metadata": {
            "type": "manual_split",
            "method": method,
            "note": (payload.get("note") or "")[:500],
            "platform_take": float(booking.get("platform_take") or 0),
            "executor_take": round(float(booking.get("executor_take") or 0) + tip_amount, 2),
            "tip_amount": tip_amount,
            "base_total": base_total,
        },
        "created_at": datetime.now(timezone.utc),
    }
    await db.payment_transactions.insert_one(txn)

    booking_update = {
        "payment_status": "pending_verification",
        "payment_method": method,
        "payment_session_id": txn_id,
        "manual_payment_submitted_at": datetime.now(timezone.utc),
    }
    if tip_amount > 0:
        booking_update["tip_amount"] = tip_amount
    await db.bookings.update_one({"booking_id": booking_id}, {"$set": booking_update})

    # Mirror the pending payment status onto the linked task so the client UI
    # immediately reflects "waiting for admin verification" instead of still
    # showing the green "Pay task" button.
    task_update = {
        "payment_status": "pending_verification",
        "payment_method": method,
        "manual_payment_submitted_at": datetime.now(timezone.utc),
        "updated_at": datetime.now(timezone.utc),
    }
    if tip_amount > 0:
        task_update["tip_amount"] = tip_amount
    await db.tasks.update_many({"booking_id": booking_id}, {"$set": task_update})

    # Notify admin to verify
    admin = await db.users.find_one({"role": "admin"}, {"_id": 0, "user_id": 1})
    if admin:
        try:
            await notify_user(
                admin["user_id"],
                "manual_payment_pending",
                "Payment awaiting confirmation",
                f"The client sent a {method.upper()} payment for booking {booking_id}. Check your account and confirm in admin.",
                related_id=booking_id,
                related_type="booking",
                channels=["inapp", "push", "email"],
            )
        except Exception:
            pass
    # Notify provider so they can confirm receipt of their share independently
    provider_id = booking.get("provider_id")
    if provider_id:
        try:
            executor_amt = round(float(booking.get("executor_take") or 0) + tip_amount, 2)
            tip_msg = f" (incl. ${tip_amount:.0f} tip)" if tip_amount > 0 else ""
            await notify_user(
                provider_id,
                "manual_payment_pending",
                "The client sent you a payment",
                f"The client reported sending you ${executor_amt:.2f}{tip_msg} via {method.upper()}. Check your account and confirm receipt in the task details.",
                related_id=booking_id,
                related_type="booking",
                channels=["inapp", "push", "email", "sms"],
            )
        except Exception:
            pass
    return {"ok": True, "transaction_id": txn_id, "status": "pending_verification"}


# ──────────────────────────────────────────────────────────────────────
# Two-step verification: provider self-confirms receipt of their share.
# When BOTH executor_confirmed AND admin_confirmed are true → task becomes
# fully paid. Either party can be first.
# ──────────────────────────────────────────────────────────────────────
async def _finalize_payment_if_both_confirmed(booking_id: str):
    """Bump task.status to PAID iff executor_confirmed AND admin_confirmed are both True.
    Returns the resolved payment status string."""
    b = await db.bookings.find_one({"booking_id": booking_id}, {"_id": 0})
    if not b:
        return None
    exec_ok = bool(b.get("executor_confirmed"))
    admin_ok = bool(b.get("admin_confirmed"))
    if exec_ok and admin_ok:
        now = datetime.now(timezone.utc)
        await db.bookings.update_one(
            {"booking_id": booking_id},
            {"$set": {
                "status": "paid",
                "payment_status": "paid",
                "paid_at": now,
            }},
        )
        await db.tasks.update_many(
            {"booking_id": booking_id},
            {"$set": {"status": TaskStatus.PAID, "payment_status": "paid", "paid_at": now, "updated_at": now}},
        )
        # Loyalty: award points to the client once the manual payment is fully confirmed
        await _accrue_order_points(booking_id, float(b.get("final_price") or b.get("total_amount") or 0))
        # Notify all participants
        for uid_key, role_label in (("client_id", "client"), ("provider_id", "pro")):
            uid = b.get(uid_key)
            if not uid:
                continue
            try:
                await notify_user(
                    uid,
                    "payment_fully_confirmed",
                    "Task fully paid ✅",
                    "The admin and the pro confirmed receipt of funds. The task is closed.",
                    related_id=booking_id, related_type="booking",
                    channels=["inapp", "push", "email"],
                )
            except Exception:
                pass
        return "paid"
    if exec_ok:
        return "executor_confirmed"
    if admin_ok:
        return "admin_confirmed"
    return b.get("payment_status") or "pending_verification"


@api_router.post("/admin/test/mark-user-paid")
async def admin_test_mark_user_paid(
    payload: Dict[str, Any] = Body(...),
    current_user: User = Depends(require_admin),
):
    """TEST helper — marks ALL bookings/tasks of a given user as fully paid.
    Body: {"email": "client@..."} (matches client or provider role)."""
    email = (payload.get("email") or "").strip().lower()
    if not email:
        raise HTTPException(status_code=422, detail="email required")
    u = await db.users.find_one({"email": {"$regex": f"^{re.escape(email)}$", "$options": "i"}}, {"_id": 0, "user_id": 1, "role": 1, "email": 1})
    if not u:
        raise HTTPException(status_code=404, detail=f"User '{email}' not found")
    uid = u["user_id"]
    now = datetime.now(timezone.utc)
    q = {"$or": [{"client_id": uid}, {"provider_id": uid}]}
    set_payload = {
        "status": "paid",
        "payment_status": "paid",
        "executor_confirmed": True,
        "admin_confirmed": True,
        "paid_at": now,
    }
    bookings_res = await db.bookings.update_many(q, {"$set": set_payload})
    task_set = {**set_payload, "status": TaskStatus.PAID, "updated_at": now}
    tasks_res = await db.tasks.update_many(q, {"$set": task_set})
    return {
        "ok": True,
        "user_email": u["email"],
        "role": u.get("role"),
        "bookings_updated": bookings_res.modified_count,
        "tasks_updated": tasks_res.modified_count,
    }


@api_router.post("/admin/payments/backfill-paid-status")
async def backfill_paid_status(current_user: User = Depends(require_admin)):
    """One-time fixer: for bookings where both executor_confirmed AND admin_confirmed
    are True but status is still 'completed_pending_payment', bump them to 'paid'.
    Also mirrors onto tasks."""
    cursor = db.bookings.find(
        {"executor_confirmed": True, "admin_confirmed": True, "status": {"$ne": "paid"}},
        {"_id": 0, "booking_id": 1},
    )
    fixed = 0
    async for b in cursor:
        await _finalize_payment_if_both_confirmed(b["booking_id"])
        fixed += 1
    return {"ok": True, "fixed": fixed}


@api_router.post("/payments/executor-confirm")
async def executor_confirm_manual_payment(
    payload: Dict[str, Any] = Body(...),
    current_user: User = Depends(get_current_user),
):
    """Provider clicks "I received my share" — confirms they received the
    manual payment. Sets executor_confirmed=True on the booking and linked
    task. Final task.status=paid only after admin ALSO confirms."""
    booking_id = payload.get("booking_id")
    action = (payload.get("action") or "confirm").lower()  # confirm | reject
    if not booking_id:
        raise HTTPException(status_code=422, detail="booking_id required")
    if action not in ("confirm", "reject"):
        raise HTTPException(status_code=422, detail="action must be confirm|reject")
    b = await db.bookings.find_one({"booking_id": booking_id}, {"_id": 0})
    if not b:
        raise HTTPException(status_code=404, detail="Booking not found")
    if b.get("provider_id") != current_user.user_id and current_user.role != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Access denied")
    if b.get("payment_status") not in ("pending_verification", "paid", "executor_confirmed", "admin_confirmed"):
        raise HTTPException(status_code=400, detail="Payment not awaiting confirmation")

    now = datetime.now(timezone.utc)
    if action == "confirm":
        await db.bookings.update_one(
            {"booking_id": booking_id},
            {"$set": {"executor_confirmed": True, "executor_confirmed_at": now}},
        )
        await db.tasks.update_many(
            {"booking_id": booking_id},
            {"$set": {"executor_confirmed": True, "executor_confirmed_at": now, "updated_at": now}},
        )
        new_status = await _finalize_payment_if_both_confirmed(booking_id)
        # Notify client + admin
        for uid in [b.get("client_id")]:
            if uid:
                try:
                    await notify_user(
                        uid,
                        "executor_confirmed_payment",
                        "The pro confirmed receipt",
                        "Waiting only for the admin's confirmation." if new_status != "paid" else "Task fully paid.",
                        related_id=booking_id, related_type="booking",
                    )
                except Exception:
                    pass
        admin = await db.users.find_one({"role": "admin"}, {"_id": 0, "user_id": 1})
        if admin and new_status != "paid":
            try:
                await notify_user(
                    admin["user_id"],
                    "executor_confirmed_payment",
                    "The pro confirmed the payment",
                    f"The pro confirmed receipt for booking {booking_id}. Your share still needs confirmation.",
                    related_id=booking_id, related_type="booking",
                )
            except Exception:
                pass
        return {"ok": True, "payment_status": new_status or "executor_confirmed"}
    else:
        # Executor rejects — mark as disputed; admin must intervene
        await db.bookings.update_one(
            {"booking_id": booking_id},
            {"$set": {"payment_status": "disputed", "executor_rejected_at": now}},
        )
        await db.tasks.update_many(
            {"booking_id": booking_id},
            {"$set": {"payment_status": "disputed", "updated_at": now}},
        )
        admin = await db.users.find_one({"role": "admin"}, {"_id": 0, "user_id": 1})
        if admin:
            try:
                await notify_user(
                    admin["user_id"],
                    "payment_disputed",
                    "⚠ Payment dispute",
                    f"The pro reported NOT receiving payment for booking {booking_id}. Contact both parties.",
                    related_id=booking_id, related_type="booking",
                    channels=["inapp", "push", "email", "sms"],
                )
            except Exception:
                pass
        # Notify client too
        if b.get("client_id"):
            try:
                await notify_user(
                    b["client_id"],
                    "payment_disputed",
                    "The pro did not receive payment",
                    "The pro did not see your transfer. The admin will contact you to clarify.",
                    related_id=booking_id, related_type="booking",
                )
            except Exception:
                pass
        return {"ok": True, "payment_status": "disputed"}


@api_router.post("/admin/payments/{transaction_id}/verify")
async def verify_manual_payment(
    transaction_id: str,
    payload: Dict[str, Any] = Body(default=None),
    current_user: User = Depends(require_admin),
):
    """Admin confirms (or rejects) a manual payment."""
    txn = await db.payment_transactions.find_one({"transaction_id": transaction_id}, {"_id": 0})
    if not txn:
        raise HTTPException(status_code=404, detail="Transaction not found")
    action = (payload or {}).get("action", "approve")  # approve | reject
    if action not in ("approve", "reject"):
        raise HTTPException(status_code=422, detail="action must be approve|reject")
    if action == "approve":
        # Admin confirms their share (commission) was received. Final paid only
        # if executor ALSO confirmed receipt of their share.
        now = datetime.now(timezone.utc)
        await db.payment_transactions.update_one(
            {"transaction_id": transaction_id},
            {"$set": {"payment_status": "admin_confirmed", "verified_by": current_user.user_id, "verified_at": now}},
        )
        await db.bookings.update_one(
            {"booking_id": txn["booking_id"]},
            {"$set": {"admin_confirmed": True, "admin_confirmed_at": now}},
        )
        await db.tasks.update_many(
            {"booking_id": txn["booking_id"]},
            {"$set": {"admin_confirmed": True, "admin_confirmed_at": now, "updated_at": now}},
        )
        final_status = await _finalize_payment_if_both_confirmed(txn["booking_id"])
        # Notify client + provider
        b = await db.bookings.find_one({"booking_id": txn["booking_id"]}, {"_id": 0})
        notify_targets = []
        if b and b.get("client_id"):
            notify_targets.append(b["client_id"])
        if b and b.get("provider_id") and not b.get("executor_confirmed"):
            notify_targets.append(b["provider_id"])
        for uid in notify_targets:
            try:
                await notify_user(
                    uid,
                    "admin_confirmed_payment",
                    "The admin confirmed the commission",
                    "Waiting for the pro's confirmation." if final_status != "paid" else "Task fully paid.",
                    related_id=txn["booking_id"], related_type="booking",
                )
            except Exception:
                pass
        return {"ok": True, "payment_status": final_status or "admin_confirmed"}
    else:
        # Reject — mark txn rejected, booking disputed
        now = datetime.now(timezone.utc)
        await db.payment_transactions.update_one(
            {"transaction_id": transaction_id},
            {"$set": {"payment_status": "rejected", "verified_by": current_user.user_id, "verified_at": now}},
        )
        await db.bookings.update_one(
            {"booking_id": txn["booking_id"]},
            {"$set": {"payment_status": "disputed"}},
        )
        await db.tasks.update_many(
            {"booking_id": txn["booking_id"]},
            {"$set": {"payment_status": "disputed", "updated_at": now}},
        )
        # Notify client
        if txn.get("user_id"):
            try:
                await notify_user(
                    txn["user_id"],
                    "payment_rejected",
                    "Payment rejected",
                    "The admin could not find your payment. Check the details and try again.",
                    related_id=txn["booking_id"], related_type="booking",
                )
            except Exception:
                pass
        return {"ok": True, "payment_status": "rejected"}


@api_router.get("/admin/payment-stats")
async def admin_payment_stats(
    year: Optional[int] = None,
    month: Optional[int] = None,
    sort: str = "date_desc",
    current_user: User = Depends(require_admin),
):
    """Admin payment statistics: who paid, when, for which task, amounts, totals,
    plus a per-month/year breakdown. Optional filters by year and month."""
    query = {"payment_status": {"$in": ["paid", "admin_confirmed"]}}
    txns = await db.payment_transactions.find(query, {"_id": 0}).to_list(2000)

    # Cache lookups
    booking_ids = list({t.get("booking_id") for t in txns if t.get("booking_id")})
    bookings = {b["booking_id"]: b for b in await db.bookings.find(
        {"booking_id": {"$in": booking_ids}}, {"_id": 0}).to_list(2000)} if booking_ids else {}
    user_ids = set()
    for t in txns:
        if t.get("user_id"):
            user_ids.add(t["user_id"])
    for b in bookings.values():
        if b.get("provider_id"):
            user_ids.add(b["provider_id"])
        if b.get("client_id"):
            user_ids.add(b["client_id"])
    users = {u["user_id"]: u for u in await db.users.find(
        {"user_id": {"$in": list(user_ids)}}, {"_id": 0, "user_id": 1, "name": 1, "email": 1}).to_list(2000)} if user_ids else {}

    def uname(uid):
        u = users.get(uid) or {}
        return u.get("name") or u.get("email") or "—"

    payments = []
    total_amount = 0.0
    total_commission = 0.0
    by_month: Dict[str, Dict[str, Any]] = {}

    for t in txns:
        dt = t.get("created_at")
        if isinstance(dt, str):
            try:
                dt = datetime.fromisoformat(dt.replace("Z", "+00:00"))
            except Exception:
                dt = None
        if not isinstance(dt, datetime):
            continue
        if year and dt.year != year:
            continue
        if month and dt.month != month:
            continue
        b = bookings.get(t.get("booking_id"), {})
        meta = t.get("metadata") or {}
        gateway = meta.get("gateway") or b.get("payment_gateway") or ("stripe" if "stripe" in (meta.get("kind") or "") else "manual")
        commission = (meta.get("platform_amount", 0) / 100.0) if meta.get("platform_amount") else float(b.get("platform_take") or 0)
        amount = float(t.get("amount") or 0)
        total_amount += amount
        total_commission += commission
        key = f"{dt.year}-{dt.month:02d}"
        if key not in by_month:
            by_month[key] = {"year": dt.year, "month": dt.month, "total": 0.0, "commission": 0.0, "count": 0}
        by_month[key]["total"] += amount
        by_month[key]["commission"] += commission
        by_month[key]["count"] += 1
        payments.append({
            "transaction_id": t.get("transaction_id"),
            "date": dt.isoformat(),
            "client_name": uname(t.get("user_id") or b.get("client_id")),
            "executor_name": uname(b.get("provider_id")) if b.get("provider_id") else "—",
            "task_title": b.get("title") or "—",
            "category": b.get("category"),
            "amount": round(amount, 2),
            "commission": round(commission, 2),
            "currency": (t.get("currency") or "usd").upper(),
            "method": gateway,
            "status": t.get("payment_status"),
        })

    reverse = not sort.endswith("asc")
    if sort.startswith("amount"):
        payments.sort(key=lambda p: p["amount"], reverse=reverse)
    else:
        payments.sort(key=lambda p: p["date"], reverse=reverse)

    months = sorted(by_month.values(), key=lambda m: (m["year"], m["month"]), reverse=True)
    years = sorted({m["year"] for m in by_month.values()}, reverse=True)

    return {
        "payments": payments,
        "total_amount": round(total_amount, 2),
        "total_commission": round(total_commission, 2),
        "total_count": len(payments),
        "by_month": [{**m, "total": round(m["total"], 2), "commission": round(m["commission"], 2)} for m in months],
        "available_years": years,
        "filters": {"year": year, "month": month, "sort": sort},
    }


# ─── Unpaid-service blocking (client can't order until paid / admin resolves) ──
UNPAID_BLOCK_HOURS = 24
_UNPAID_PAY_STATES = [None, "pending"]
PAYMENT_BLOCKED_MSG = ("You have a completed service that hasn't been paid yet. "
                       "Please pay for it first to book a new pro. If you think this is a mistake, contact support.")


def _as_dt(v):
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    if isinstance(v, str) and v:
        try:
            d = datetime.fromisoformat(v.replace("Z", "+00:00"))
            return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
        except ValueError:
            return None
    return None


async def _unpaid_items(client_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """Completed-but-unpaid bookings + standalone tasks (normalized)."""
    base = {"status": "completed_pending_payment", "payment_status": {"$in": _UNPAID_PAY_STATES}}
    bq = dict(base)
    tq = {**base, "$or": [{"booking_id": None}, {"booking_id": {"$exists": False}}, {"booking_id": ""}]}
    if client_id:
        bq["client_id"] = client_id
        tq["client_id"] = client_id
    items: List[Dict[str, Any]] = []
    for b in await db.bookings.find(bq, {"_id": 0}).sort("completed_at", 1).to_list(1000):
        t = await db.tasks.find_one({"booking_id": b["booking_id"]}, {"_id": 0, "task_id": 1, "final_price": 1, "completed_at": 1})
        items.append({
            "kind": "booking", "id": b["booking_id"], "task_id": (t or {}).get("task_id"),
            "client_id": b.get("client_id"), "provider_id": b.get("provider_id"),
            "title": b.get("title") or b.get("service_name") or "Service",
            "amount": (t or {}).get("final_price") or b.get("total_price"),
            "completed_at": _as_dt(b.get("completed_at") or (t or {}).get("completed_at") or b.get("updated_at") or b.get("created_at")),
        })
    for t in await db.tasks.find(tq, {"_id": 0}).sort("completed_at", 1).to_list(1000):
        items.append({
            "kind": "task", "id": t["task_id"], "task_id": t["task_id"],
            "client_id": t.get("client_id") or t.get("user_id"), "provider_id": t.get("provider_id"),
            "title": t.get("title") or "Task", "amount": t.get("final_price"),
            "completed_at": _as_dt(t.get("completed_at") or t.get("actual_end_time") or t.get("updated_at") or t.get("created_at")),
        })
    return items


def _is_overdue(item: Dict[str, Any], unblocked_at: Optional[datetime]) -> bool:
    c = item.get("completed_at")
    if not c or c > datetime.now(timezone.utc) - timedelta(hours=UNPAID_BLOCK_HOURS):
        return False
    return not (unblocked_at and c <= unblocked_at)


async def _payment_block_state(user_id: str) -> Tuple[bool, List[Dict[str, Any]], Optional[datetime]]:
    u = await db.users.find_one({"user_id": user_id}, {"_id": 0, "payment_unblocked_at": 1})
    unblocked_at = _as_dt((u or {}).get("payment_unblocked_at"))
    items = await _unpaid_items(user_id)
    return any(_is_overdue(i, unblocked_at) for i in items), items, unblocked_at


async def _assert_not_payment_blocked(user: "User"):
    if user.role != UserRole.CLIENT:
        return
    blocked, _, _ = await _payment_block_state(user.user_id)
    if blocked:
        raise HTTPException(status_code=403, detail=PAYMENT_BLOCKED_MSG)


def _unpaid_out(i: Dict[str, Any], unblocked_at: Optional[datetime]) -> Dict[str, Any]:
    c = i.get("completed_at")
    return {**i, "completed_at": c.isoformat() if c else None, "overdue": _is_overdue(i, unblocked_at)}


@api_router.get("/admin/unpaid-clients")
async def admin_unpaid_clients(current_user: User = Depends(require_admin)):
    items = await _unpaid_items()
    by_client: Dict[str, List[Dict[str, Any]]] = {}
    for i in items:
        if i.get("client_id"):
            by_client.setdefault(i["client_id"], []).append(i)
    out = []
    for cid, its in by_client.items():
        u = await db.users.find_one({"user_id": cid}, {"_id": 0, "name": 1, "email": 1, "phone": 1, "payment_unblocked_at": 1}) or {}
        ub = _as_dt(u.get("payment_unblocked_at"))
        rows = [_unpaid_out(i, ub) for i in its]
        for r in rows:
            p = await db.users.find_one({"user_id": r.get("provider_id")}, {"_id": 0, "name": 1}) if r.get("provider_id") else None
            r["provider_name"] = (p or {}).get("name")
        out.append({
            "client_id": cid, "name": u.get("name"), "email": u.get("email"), "phone": u.get("phone"),
            "blocked": any(r["overdue"] for r in rows),
            "unblocked_at": ub.isoformat() if ub else None,
            "total_due": round(sum(float(r.get("amount") or 0) for r in rows), 2),
            "items": rows,
        })
    out.sort(key=lambda c: (not c["blocked"], -(c["total_due"] or 0)))
    return {"clients": out, "block_hours": UNPAID_BLOCK_HOURS}


@api_router.post("/admin/users/{user_id}/payment-unblock")
async def admin_payment_unblock(user_id: str, current_user: User = Depends(require_admin)):
    now = datetime.now(timezone.utc)
    r = await db.users.update_one({"user_id": user_id}, {"$set": {"payment_unblocked_at": now, "payment_unblocked_by": current_user.user_id}})
    if not r.matched_count:
        raise HTTPException(status_code=404, detail="Client not found")
    return {"ok": True, "unblocked_at": now.isoformat()}


@api_router.post("/admin/unpaid/mark-paid")
async def admin_mark_paid(payload: Dict[str, Any] = Body(default={}), current_user: User = Depends(require_admin)):
    kind, item_id = payload.get("kind"), payload.get("id")
    note = str(payload.get("note") or "").strip()[:300]
    now = datetime.now(timezone.utc)
    mark = {"status": "paid", "payment_status": "paid", "paid_at": now, "updated_at": now,
            "paid_by_admin": True, "paid_by_admin_at": now, "paid_by_admin_id": current_user.user_id,
            "paid_by_admin_note": note}
    if kind == "booking":
        b = await db.bookings.find_one({"booking_id": item_id}, {"_id": 0, "status": 1})
        if not b:
            raise HTTPException(status_code=404, detail="Booking not found")
        if b.get("status") != "completed_pending_payment":
            raise HTTPException(status_code=400, detail="This service is not waiting for payment")
        await db.bookings.update_one({"booking_id": item_id}, {"$set": mark})
        await db.tasks.update_one({"booking_id": item_id}, {"$set": mark})
    elif kind == "task":
        t = await db.tasks.find_one({"task_id": item_id}, {"_id": 0, "status": 1, "booking_id": 1})
        if not t:
            raise HTTPException(status_code=404, detail="Task not found")
        if t.get("status") != "completed_pending_payment":
            raise HTTPException(status_code=400, detail="This service is not waiting for payment")
        await db.tasks.update_one({"task_id": item_id}, {"$set": mark})
        if t.get("booking_id"):
            await db.bookings.update_one({"booking_id": t["booking_id"]}, {"$set": mark})
    else:
        raise HTTPException(status_code=422, detail="kind must be booking or task")
    return {"ok": True}


@api_router.get("/admin/paid-by-admin")
async def admin_paid_by_admin(current_user: User = Depends(require_admin)):
    rows = []
    for b in await db.bookings.find({"paid_by_admin": True}, {"_id": 0}).sort("paid_by_admin_at", -1).to_list(300):
        bt = await db.tasks.find_one({"booking_id": b["booking_id"]}, {"_id": 0, "final_price": 1})
        rows.append({"kind": "booking", "id": b["booking_id"], "client_id": b.get("client_id"), "provider_id": b.get("provider_id"),
                     "title": b.get("title") or b.get("service_name") or "Service", "amount": (bt or {}).get("final_price") or b.get("total_price"),
                     "paid_by_admin_at": b.get("paid_by_admin_at"), "note": b.get("paid_by_admin_note")})
    for t in await db.tasks.find({"paid_by_admin": True, "$or": [{"booking_id": None}, {"booking_id": {"$exists": False}}, {"booking_id": ""}]}, {"_id": 0}).sort("paid_by_admin_at", -1).to_list(300):
        rows.append({"kind": "task", "id": t["task_id"], "client_id": t.get("client_id"), "provider_id": t.get("provider_id"),
                     "title": t.get("title") or "Task", "amount": t.get("final_price"),
                     "paid_by_admin_at": t.get("paid_by_admin_at"), "note": t.get("paid_by_admin_note")})
    for r in rows:
        c = await db.users.find_one({"user_id": r.get("client_id")}, {"_id": 0, "name": 1, "email": 1}) if r.get("client_id") else None
        p = await db.users.find_one({"user_id": r.get("provider_id")}, {"_id": 0, "name": 1}) if r.get("provider_id") else None
        r["client_name"], r["client_email"], r["provider_name"] = (c or {}).get("name"), (c or {}).get("email"), (p or {}).get("name")
        d = _as_dt(r.get("paid_by_admin_at"))
        r["paid_by_admin_at"] = d.isoformat() if d else None
    rows.sort(key=lambda r: r.get("paid_by_admin_at") or "", reverse=True)
    return {"items": rows}


@api_router.get("/payments/reminders")
async def get_payment_reminders(current_user: User = Depends(get_current_user)):
    """Return counts of pending payment-related actions for the current user.
    Used by the in-app top reminder banner.
    Client → tasks waiting for payment
    Provider → tasks waiting for executor confirmation
    Admin → all pending payments needing admin verification
    Returns first_pending_id so the banner can deep-link directly to the relevant detail page.
    """
    counts: Dict[str, Any] = {
        "role": current_user.role,
        "needs_pay": 0,
        "needs_executor_confirm": 0,
        "needs_admin_verify": 0,
        "first_pending_id": None,        # booking_id (client/admin) or task_id (executor)
        "first_pending_kind": None,       # 'booking' | 'task'
    }
    if current_user.role == UserRole.CLIENT:
        q = {
            "client_id": current_user.user_id,
            "status": "completed_pending_payment",
            "$or": [{"payment_status": {"$exists": False}}, {"payment_status": "pending"}],
        }
        counts["needs_pay"] = await db.bookings.count_documents(q)
        blocked, unpaid, unblocked_at = await _payment_block_state(current_user.user_id)
        counts["blocked"] = blocked
        if blocked:
            counts["needs_pay"] = max(counts["needs_pay"], len(unpaid))
            od = next((i for i in unpaid if _is_overdue(i, unblocked_at)), None)
            if od:
                counts["first_pending_id"] = od.get("task_id") or od["id"]
                counts["first_pending_kind"] = "task" if od.get("task_id") else "booking"
        if counts["needs_pay"] > 0:
            first = await db.bookings.find_one(q, {"_id": 0, "booking_id": 1}, sort=[("created_at", -1)])
            if first:
                # Map booking -> linked task (task-detail is the UI entry point with the Pay button)
                t = await db.tasks.find_one({"booking_id": first["booking_id"]}, {"_id": 0, "task_id": 1})
                counts["first_pending_id"] = (t or {}).get("task_id") or first["booking_id"]
                counts["first_pending_kind"] = "task" if t else "booking"
    elif current_user.role == UserRole.PROVIDER:
        q = {
            "provider_id": current_user.user_id,
            "payment_status": "pending_verification",
            "executor_confirmed": {"$ne": True},
        }
        counts["needs_executor_confirm"] = await db.bookings.count_documents(q)
        if counts["needs_executor_confirm"] > 0:
            first = await db.bookings.find_one(q, {"_id": 0, "booking_id": 1}, sort=[("manual_payment_submitted_at", -1)])
            if first:
                t = await db.tasks.find_one({"booking_id": first["booking_id"]}, {"_id": 0, "task_id": 1})
                counts["first_pending_id"] = (t or {}).get("task_id") or first["booking_id"]
                counts["first_pending_kind"] = "task" if t else "booking"
    elif current_user.role == UserRole.ADMIN:
        counts["needs_admin_verify"] = await db.bookings.count_documents({
            "payment_status": {"$in": ["pending_verification", "executor_confirmed"]},
            "admin_confirmed": {"$ne": True},
        })
        counts["disputed"] = await db.bookings.count_documents({"payment_status": "disputed"})
        if counts["needs_admin_verify"] > 0 or counts.get("disputed", 0) > 0:
            counts["first_pending_id"] = "all"  # link to /admin-payments list
            counts["first_pending_kind"] = "admin_list"
    return counts


@api_router.get("/admin/payments/pending")
async def list_pending_manual_payments(current_user: User = Depends(require_admin)):
    """Admin sees all manual payments awaiting verification (or already partially confirmed)."""
    # Include: payment_status=pending_verification + bookings where executor or admin confirmed but not both
    cursor = db.bookings.find(
        {"payment_status": {"$in": ["pending_verification", "executor_confirmed", "admin_confirmed", "disputed"]}},
        {"_id": 0},
    ).sort("manual_payment_submitted_at", -1).limit(100)
    bookings = await cursor.to_list(100)
    items: List[Dict[str, Any]] = []
    for b in bookings:
        # Last manual txn for this booking
        txn = await db.payment_transactions.find_one(
            {"booking_id": b["booking_id"], "payment_method": {"$in": ["paypal", "zelle", "venmo", "bank_transfer"]}},
            {"_id": 0},
            sort=[("created_at", -1)],
        )
        client = await db.users.find_one({"user_id": b.get("client_id")}, {"_id": 0, "name": 1, "email": 1, "phone": 1})
        provider = await db.users.find_one({"user_id": b.get("provider_id")}, {"_id": 0, "name": 1, "email": 1, "phone": 1, "paypal_email": 1, "zelle_handle": 1, "venmo_handle": 1})
        items.append({
            "booking_id": b["booking_id"],
            "transaction_id": txn.get("transaction_id") if txn else None,
            "title": b.get("title") or b.get("service_name"),
            "category": b.get("category"),
            "payment_status": b.get("payment_status"),
            "payment_method": b.get("payment_method"),
            "total_price": b.get("total_price"),
            "platform_take": b.get("platform_take"),
            "executor_take": b.get("executor_take"),
            "tip_amount": b.get("tip_amount", 0),
            "commission_rate_snapshot": b.get("commission_rate_snapshot"),
            "manual_payment_submitted_at": b.get("manual_payment_submitted_at"),
            "executor_confirmed": bool(b.get("executor_confirmed")),
            "executor_confirmed_at": b.get("executor_confirmed_at"),
            "admin_confirmed": bool(b.get("admin_confirmed")),
            "admin_confirmed_at": b.get("admin_confirmed_at"),
            "client": client,
            "provider": provider,
            "created_at": b.get("created_at"),
        })
    return {"items": items, "count": len(items)}


class ProviderPayoutContacts(BaseModel):
    payout_name: Optional[str] = None
    paypal_email: Optional[str] = None
    zelle_handle: Optional[str] = None
    venmo_handle: Optional[str] = None


@api_router.put("/tasker/payout-contacts")
async def update_tasker_payout_contacts(
    data: ProviderPayoutContacts,
    current_user: User = Depends(get_current_user),
):
    """Executor saves their PayPal/Zelle/Venmo handles so clients can send manual payments."""
    if current_user.role not in [UserRole.PROVIDER, UserRole.ADMIN]:
        raise HTTPException(status_code=403, detail="Only providers can update payout contacts")
    update: Dict[str, Any] = {}
    if data.payout_name is not None:
        update["payout_name"] = data.payout_name.strip() or None
    if data.paypal_email is not None:
        update["paypal_email"] = data.paypal_email.strip() or None
    if data.zelle_handle is not None:
        update["zelle_handle"] = data.zelle_handle.strip() or None
    if data.venmo_handle is not None:
        update["venmo_handle"] = data.venmo_handle.strip() or None
    if not update:
        return {"ok": True, "updated": []}
    await db.users.update_one({"user_id": current_user.user_id}, {"$set": update})
    return {"ok": True, "updated": list(update.keys())}


@api_router.get("/tasker/payout-contacts")
async def get_tasker_payout_contacts(current_user: User = Depends(get_current_user)):
    if current_user.role not in [UserRole.PROVIDER, UserRole.ADMIN]:
        raise HTTPException(status_code=403, detail="Only providers")
    u = await db.users.find_one(
        {"user_id": current_user.user_id},
        {"_id": 0, "payout_name": 1, "paypal_email": 1, "zelle_handle": 1, "venmo_handle": 1},
    ) or {}
    return {
        "payout_name": u.get("payout_name"),
        "paypal_email": u.get("paypal_email"),
        "zelle_handle": u.get("zelle_handle"),
        "venmo_handle": u.get("venmo_handle"),
    }


# ==================== END PAYMENT METHODS ====================


# ==================== HELP CENTER / SUPPORT ====================

FAQ_DEFAULT_UK = [
    {
        "category": "General",
        "items": [
            {"q": "What is Ono-Fix?", "a": "Ono-Fix is a home services marketplace. Clients find trusted pros nearby, and pros receive orders and payments."},
            {"q": "Is registration free?", "a": "Yes, registering as both a client and a pro is completely free."},
        ],
    },
    {
        "category": "For clients",
        "items": [
            {"q": "How do I book a service?", "a": "On the home screen choose a category → describe the task → enter the address and time → pick a pro → submit the order."},
            {"q": "How do I pay for the work?", "a": "After the pro finishes the work, you'll see a \"Pay\" button. You can pay by card via Stripe — the money is split automatically between the platform and the pro."},
            {"q": "What if I'm not satisfied with the work?", "a": "Contact the pro in the built-in chat. If you can't reach an agreement — write to us via the form below and we'll resolve it."},
            {"q": "Can I cancel an order?", "a": "Yes, before the pro starts the work — with no penalties. After work begins — coordinate directly with the pro."},
        ],
    },
    {
        "category": "For pros",
        "items": [
            {"q": "How do I start receiving orders?", "a": "Register → set your location, schedule, and pricing → wait for a push notification about a new order → tap \"Accept\"."},
            {"q": "How do I get paid?", "a": "Connect Stripe Connect under \"Earnings\" → \"Payout method\". After each client payment, money is automatically transferred to your card/bank."},
            {"q": "What is the platform commission?", "a": "The platform admin sets the commission for each category. You see your rate, and the client sees the total amount including the commission."},
            {"q": "What if I can't take an order?", "a": "Tap \"Decline\" — the order returns to the queue and the client can choose another pro. This does not penalize your rating."},
        ],
    },
    {
        "category": "Payments",
        "items": [
            {"q": "Which payment methods are accepted?", "a": "Currently — bank cards (Visa, Mastercard, Amex) via Stripe Checkout. We'll add Apple Pay and Google Pay in the future."},
            {"q": "Is it safe to enter my card?", "a": "Yes. Payments are processed by Stripe — a certified PCI DSS Level 1 processor. We never see or store your full card number."},
            {"q": "How do I get a receipt?", "a": "Stripe automatically sends a receipt to the email you entered during payment."},
        ],
    },
]


@api_router.get("/help/admin-contact")
async def get_admin_contact():
    """Public — returns the first available admin so users can start a chat with them."""
    admin = await db.users.find_one(
        {"role": "admin"},
        {"_id": 0, "user_id": 1, "full_name": 1, "username": 1, "email": 1, "picture": 1},
    )
    if not admin:
        raise HTTPException(status_code=503, detail="No admin assigned yet")
    return {
        "user_id": admin["user_id"],
        "name": admin.get("full_name") or admin.get("username") or "Ono-Fix Support",
        "avatar": admin.get("picture"),
    }


@api_router.get("/help/faq")
async def get_faq():
    """Public FAQ list. Returns the canonical Ukrainian FAQ."""
    # could be overridden by db.faq in future
    return {"categories": FAQ_DEFAULT_UK}


@api_router.get("/help/support-info")
async def get_support_info():
    """Public — returns the contact email/phone that should be shown to users."""
    keys = await _get_integration_keys()
    return {
        "support_email": keys.get("support_email") or "Nexus.ss.llc@gmail.com",
        "support_phone": keys.get("support_phone"),
    }


class SupportRequestCreate(BaseModel):
    name: str
    email: str
    subject: Optional[str] = "Contact form request"
    message: str
    category: Optional[str] = None  # bug / feature / billing / other


@api_router.post("/help/support-request")
async def submit_support_request(data: SupportRequestCreate, request: Request):
    """Anyone (incl. guests) can send a support message.
    Persists to db.support_requests and emails the admin via SendGrid (if configured)."""
    name = (data.name or "").strip()
    email = (data.email or "").strip()
    message = (data.message or "").strip()
    if len(name) < 2 or len(name) > 100:
        raise HTTPException(status_code=422, detail="Name: 2–100 characters")
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        raise HTTPException(status_code=422, detail="Invalid email")
    if len(message) < 10 or len(message) > 5000:
        raise HTTPException(status_code=422, detail="Message: 10–5000 characters")

    # Try to attach user_id if request is authenticated
    user_id: Optional[str] = None
    try:
        auth = request.headers.get("authorization", "")
        if auth.startswith("Bearer "):
            sess = await db.user_sessions.find_one({"session_token": auth[7:]}, {"_id": 0, "user_id": 1})
            if sess:
                user_id = sess.get("user_id")
    except Exception:
        pass

    req_id = f"sup_{uuid.uuid4().hex[:12]}"
    doc = {
        "request_id": req_id,
        "name": name,
        "email": email,
        "subject": (data.subject or "").strip() or "Contact form request",
        "message": message,
        "category": (data.category or "").strip() or "other",
        "user_id": user_id,
        "user_agent": request.headers.get("user-agent"),
        "ip": request.client.host if request.client else None,
        "status": "new",
        "created_at": datetime.now(timezone.utc),
    }
    await db.support_requests.insert_one(doc)

    # Email admin (best-effort)
    keys = await _get_integration_keys()
    admin_email = keys.get("support_email") or "Nexus.ss.llc@gmail.com"
    body = (
        f"New message from the Ono-Fix form\n\n"
        f"From: {name} <{email}>\n"
        f"Category: {doc['category']}\n"
        f"Subject: {doc['subject']}\n\n"
        f"Message:\n{message}\n\n"
        f"---\n"
        f"User ID: {user_id or 'guest'}\n"
        f"IP: {doc['ip']}\n"
        f"User-Agent: {doc['user_agent']}\n"
        f"Request ID: {req_id}\n"
    )
    asyncio.create_task(
        _notify_admins_support_request(doc, f"[Ono-Fix Support] {doc['subject']}", body)
    )
    return {"ok": True, "request_id": req_id}


@api_router.get("/admin/support-requests")
async def list_support_requests(
    status: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
    current_user: User = Depends(require_admin_or_support),
):
    q: Dict[str, Any] = {}
    if status:
        q["status"] = status
    cursor = db.support_requests.find(q, {"_id": 0}).sort("created_at", -1).skip(max(0, offset)).limit(min(200, max(1, limit)))
    items = await cursor.to_list(200)
    total = await db.support_requests.count_documents(q)
    return {"items": items, "total": total}


@api_router.put("/admin/support-requests/{request_id}")
async def update_support_request(
    request_id: str,
    payload: Dict[str, Any] = Body(...),
    current_user: User = Depends(require_admin_or_support),
):
    new_status = payload.get("status")
    notes = payload.get("notes")
    update: Dict[str, Any] = {}
    if new_status in ("new", "in_progress", "resolved", "closed"):
        update["status"] = new_status
    if notes is not None:
        update["admin_notes"] = str(notes)
    if not update:
        raise HTTPException(status_code=422, detail="Nothing to update")
    update["updated_at"] = datetime.now(timezone.utc)
    res = await db.support_requests.update_one({"request_id": request_id}, {"$set": update})
    if not res.matched_count:
        raise HTTPException(status_code=404, detail="Not found")
    return {"ok": True}


# ---------- Support inbox notification settings (email / push / telegram) ----------
SUPPORT_NOTIFY_ROLES = ["admin", "moderator", "support"]


async def _get_support_notify_settings() -> Dict[str, Any]:
    """Which channels alert the team about a new support request."""
    doc = await db.app_settings.find_one({"setting_id": "support_notify"}, {"_id": 0}) or {}
    keys = await _get_integration_keys()
    return {
        "email": doc.get("email", True) is not False,
        "push": doc.get("push", True) is not False,
        "telegram": doc.get("telegram", True) is not False,
        "email_address": (doc.get("email_address") or keys.get("support_email") or "support@ono-fix.com").strip(),
    }


async def _support_notify_status() -> Dict[str, Any]:
    """What is ready on the server: email keys, VAPID keys + subscriptions, bot token."""
    keys = await _get_integration_keys()
    email_ready = bool(keys.get("resend_api_key") or keys.get("sendgrid_api_key"))
    push_ready = bool(keys.get("vapid_private_key") and keys.get("vapid_public_key"))
    token_ready = bool((keys.get("telegram_bot_token") or "").strip())
    admin_ids = await _telegram_admin_chat_ids() if token_ready else []
    admin_ids = [c for c in admin_ids if c]
    push_devices = 0
    try:
        admins = await db.users.find(
            {"role": {"$in": SUPPORT_NOTIFY_ROLES}}, {"_id": 0, "user_id": 1}
        ).to_list(200)
        ids = [a.get("user_id") for a in admins if a.get("user_id")]
        if ids:
            push_devices = await db.push_subscriptions.count_documents({"user_id": {"$in": ids}})
    except Exception:
        push_devices = 0
    return {
        "email_ready": email_ready,
        "push_ready": push_ready,
        "push_devices": push_devices,
        "telegram_token_ready": token_ready,
        "telegram_bot_username": keys.get("telegram_bot_username"),
        "telegram_admin_chats": len(admin_ids),
    }


async def _notify_admins_support_request(doc: Dict[str, Any], subject: str, body: str) -> None:
    """Best-effort alert about a new support request on the enabled channels."""
    try:
        settings = await _get_support_notify_settings()
        if settings.get("email"):
            await _send_email_now(settings.get("email_address") or "support@ono-fix.com", subject, body)
        if settings.get("push"):
            title = "New support request"
            text = f"{doc.get('name') or 'Guest'}: {(doc.get('subject') or doc.get('message') or '')[:120]}"
            admins = await db.users.find(
                {"role": {"$in": SUPPORT_NOTIFY_ROLES}}, {"_id": 0, "user_id": 1}
            ).to_list(200)
            for a in admins:
                uid = a.get("user_id")
                if uid:
                    try:
                        await _send_web_push(uid, title, text, "/admin-support-requests")
                    except Exception:
                        pass
        if settings.get("telegram"):
            safe = (
                body.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            )[:3500]
            await _notify_admins_telegram(f"<b>New support request</b>\n{safe}")
    except Exception as ex:
        logger.warning("Support request notify failed: %s", ex)


@api_router.get("/admin/support-notify")
async def get_support_notify(current_user: User = Depends(require_admin_or_support)):
    return {
        "settings": await _get_support_notify_settings(),
        "status": await _support_notify_status(),
    }


@api_router.put("/admin/support-notify")
async def update_support_notify(
    payload: Dict[str, Any] = Body(default={}),
    current_user: User = Depends(require_admin_or_support),
):
    update: Dict[str, Any] = {}
    for k in ("email", "push", "telegram"):
        if k in payload and payload[k] is not None:
            update[k] = bool(payload[k])
    if "email_address" in payload and payload["email_address"] is not None:
        addr = str(payload["email_address"]).strip()
        if addr and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", addr):
            raise HTTPException(status_code=422, detail="Invalid email address")
        update["email_address"] = addr
    if not update:
        raise HTTPException(status_code=422, detail="Nothing to update")
    update["updated_at"] = datetime.now(timezone.utc)
    await db.app_settings.update_one(
        {"setting_id": "support_notify"}, {"$set": update}, upsert=True
    )
    return {
        "ok": True,
        "settings": await _get_support_notify_settings(),
        "status": await _support_notify_status(),
    }


@api_router.post("/admin/support-notify/test")
async def test_support_notify(
    payload: Dict[str, Any] = Body(default={}),
    current_user: User = Depends(require_admin_or_support),
):
    """Send a test alert on each enabled channel and report what happened."""
    settings = await _get_support_notify_settings()
    status = await _support_notify_status()
    result: Dict[str, Any] = {}
    if settings.get("email"):
        result["email"] = await _send_email_diagnostic(
            settings.get("email_address") or "support@ono-fix.com",
            "[Ono-Fix] Test support alert",
            "This is a test alert from the support inbox settings.\nIf you see it, email alerts work.",
        )
    if settings.get("push"):
        sent = await _send_web_push(
            current_user.user_id, "Ono-Fix — test", "Support alerts work on this device.",
            "/admin-support-requests",
        )
        if sent:
            result["push"] = {"sent": True, "devices": sent}
        elif not status.get("push_ready"):
            result["push"] = {"sent": False, "error": "Add the VAPID keys in Integrations"}
        else:
            result["push"] = {"sent": False, "error": "This browser is not subscribed. Tap \"Enable push on this browser\"."}
    if settings.get("telegram"):
        if not status.get("telegram_token_ready"):
            result["telegram"] = {"sent": False, "error": "Add the Telegram bot token in Integrations"}
        elif not status.get("telegram_admin_chats"):
            result["telegram"] = {"sent": False, "error": "No admin Telegram chat linked yet"}
        else:
            ok = await send_telegram_notification(
                (await _telegram_admin_chat_ids() or [""])[0],
                "<b>Ono-Fix — test</b>\nSupport alerts work in Telegram.",
            )
            result["telegram"] = {"sent": bool(ok)}
    return {"ok": True, "result": result}


# ==================== END HELP CENTER ====================


# ==================== BLOG / COMMUNITY FEED ROUTES ====================

# ==================== LOYALTY & REWARDS (points + referrals) ====================
# 1 point per $1 spent (client). 100 points = $1 in gift-card value at redemption.
LOYALTY_POINTS_PER_DOLLAR = 1
LOYALTY_POINT_VALUE_USD = 0.01
REFERRAL_ACTIVATION_THRESHOLD = 100.0   # friend must complete >= $100 of paid orders
REFERRAL_BONUS_POINTS = 500             # referrer gets 500 pts ($5) per activated friend
GIFT_CARD_TIERS = [
    {"value": 50, "points": 5000},
    {"value": 100, "points": 10000},
    {"value": 200, "points": 20000},
    {"value": 500, "points": 50000},
]
MIN_REDEEM_USD = 50  # minimum accumulated value a client can redeem


def _gen_referral_code() -> str:
    return "ONO" + secrets.token_hex(3).upper()  # e.g. ONO7F2A1C


async def _ensure_referral_code(user_id: str) -> str:
    u = await db.users.find_one({"user_id": user_id}, {"_id": 0, "referral_code": 1})
    code = (u or {}).get("referral_code")
    if code:
        return code
    for _ in range(6):
        code = _gen_referral_code()
        if not await db.users.find_one({"referral_code": code}, {"_id": 0, "user_id": 1}):
            await db.users.update_one({"user_id": user_id}, {"$set": {"referral_code": code}})
            return code
    code = _gen_referral_code() + secrets.token_hex(1).upper()
    await db.users.update_one({"user_id": user_id}, {"$set": {"referral_code": code}})
    return code


async def _award_points(user_id: str, amount: int, source: str, reference_id: Optional[str], description: str):
    """Atomically change a user's point balance and record a ledger entry. amount may be negative."""
    if not user_id or amount == 0:
        return
    await db.users.update_one({"user_id": user_id}, {"$inc": {"balance_points": int(amount)}})
    await db.points_transactions.insert_one({
        "txn_id": f"pts_{uuid.uuid4().hex[:12]}",
        "user_id": user_id,
        "amount": int(amount),
        "source": source,            # order | referral | redemption | reversal
        "reference_id": reference_id,
        "description": description,
        "created_at": datetime.now(timezone.utc),
    })


async def _process_referral_progress(client_id: str, amount: float, direction: int = 1):
    """Advance (direction=+1) or roll back (direction=-1) a friend's spend toward the
    $100 activation threshold; award/revoke the referrer's 500-point bonus accordingly."""
    ref = await db.referrals.find_one({"referred_id": client_id}, {"_id": 0})
    if not ref:
        return
    new_total = max(0.0, round(float(ref.get("total_spent", 0)) + direction * float(amount), 2))
    updates = {"total_spent": new_total, "updated_at": datetime.now(timezone.utc)}
    awarded = bool(ref.get("bonus_awarded"))
    referrer = ref.get("referrer_id")
    if new_total >= REFERRAL_ACTIVATION_THRESHOLD and not awarded and referrer:
        updates.update({"status": "active", "bonus_awarded": True, "activated_at": datetime.now(timezone.utc)})
        await db.referrals.update_one({"referral_id": ref["referral_id"]}, {"$set": updates})
        await _award_points(referrer, REFERRAL_BONUS_POINTS, "referral", ref["referral_id"],
                            "Referral bonus — your friend reached $100 in orders")
        try:
            await notify_user(referrer, "referral_bonus", "Referral reward earned 🎉",
                              f"Your friend completed $100 in orders — you earned {REFERRAL_BONUS_POINTS} points (${REFERRAL_BONUS_POINTS*LOYALTY_POINT_VALUE_USD:.0f})!",
                              related_id=ref["referral_id"], related_type="referral",
                              channels=["inapp", "push", "email"])
        except Exception:
            pass
    elif new_total < REFERRAL_ACTIVATION_THRESHOLD and awarded and referrer:
        # roll back a previously-awarded bonus (friend cancelled below threshold)
        updates.update({"status": "pending", "bonus_awarded": False})
        await db.referrals.update_one({"referral_id": ref["referral_id"]}, {"$set": updates})
        await _award_points(referrer, -REFERRAL_BONUS_POINTS, "reversal", ref["referral_id"],
                            "Referral bonus reversed — friend's orders dropped below $100")
    else:
        await db.referrals.update_one({"referral_id": ref["referral_id"]}, {"$set": updates})


async def _accrue_order_points(booking_id: str, client_amount: float):
    """Award loyalty points to the client for a PAID order (idempotent per booking)."""
    try:
        b = await db.bookings.find_one({"booking_id": booking_id}, {"_id": 0})
        if not b or b.get("loyalty_awarded"):
            return
        client_id = b.get("client_id")
        amount = round(float(client_amount or b.get("final_price") or b.get("total_amount") or 0), 2)
        if amount <= 0:
            # Price may live on the linked task rather than the booking — self-heal.
            task = await db.tasks.find_one({"booking_id": booking_id}, {"_id": 0, "final_price": 1, "total_amount": 1, "price": 1, "client_id": 1})
            if task:
                amount = round(float(task.get("final_price") or task.get("total_amount") or task.get("price") or 0), 2)
                client_id = client_id or task.get("client_id")
        if not client_id or amount <= 0:
            return
        pts = int(amount) * LOYALTY_POINTS_PER_DOLLAR
        await db.bookings.update_one({"booking_id": booking_id},
                                     {"$set": {"loyalty_awarded": True, "loyalty_points": pts, "loyalty_amount": amount}})
        await db.users.update_one({"user_id": client_id}, {"$inc": {"lifetime_spent": amount}})
        if pts > 0:
            await _award_points(client_id, pts, "order", booking_id, f"Earned {pts} points for a ${amount:.0f} order")
        await _process_referral_progress(client_id, amount, direction=1)
        # Provider-to-provider referral: +5 ranking hours to both when the
        # referred provider completes their FIRST paid task.
        await _process_provider_referral_bonus(b)
    except Exception as ex:
        logger.warning("loyalty accrual failed for %s: %s", booking_id, ex)


async def _process_provider_referral_bonus(booking: Dict[str, Any]):
    """When a referred PROVIDER's first task is paid, award +5 global ranking
    hours to BOTH the referrer-provider and the referred provider (once)."""
    try:
        provider_id = booking.get("provider_id")
        if not provider_id:
            return
        ref = await db.referrals.find_one({"referred_id": provider_id}, {"_id": 0})
        if not ref or ref.get("provider_bonus_awarded"):
            return
        referrer_id = ref.get("referrer_id")
        if not referrer_id or referrer_id == provider_id:
            return
        referred = await db.users.find_one({"user_id": provider_id}, {"_id": 0, "role": 1, "name": 1})
        referrer = await db.users.find_one({"user_id": referrer_id}, {"_id": 0, "role": 1, "name": 1})
        if not referred or referred.get("role") != "provider":
            return
        if not referrer or referrer.get("role") != "provider":
            return
        # mark first so concurrent payments can't double-award
        res = await db.referrals.update_one(
            {"referral_id": ref["referral_id"], "provider_bonus_awarded": {"$ne": True}},
            {"$set": {"provider_bonus_awarded": True,
                      "provider_bonus_at": datetime.now(timezone.utc),
                      "provider_bonus_hours": PROVIDER_REFERRAL_BONUS_HOURS}},
        )
        if res.modified_count == 0:
            return
        await _add_ranking_adjustment(
            provider_id, "*", PROVIDER_REFERRAL_BONUS_HOURS, "referral_bonus",
            "Bonus for completing your first paid task (you joined via a referral)", None)
        await _add_ranking_adjustment(
            referrer_id, "*", PROVIDER_REFERRAL_BONUS_HOURS, "referral_bonus",
            "Bonus — a provider you referred completed their first paid task", None)
        for pid, msg in [
            (provider_id, f"You earned +{PROVIDER_REFERRAL_BONUS_HOURS:g} ranking hours for your first paid task 🎉"),
            (referrer_id, f"A provider you referred completed their first paid task — you earned +{PROVIDER_REFERRAL_BONUS_HOURS:g} ranking hours 🎉"),
        ]:
            try:
                await notify_user(pid, "referral_bonus", "Ranking bonus earned 🎉", msg,
                                  related_id=ref["referral_id"], related_type="referral",
                                  channels=["inapp", "push", "email"])
            except Exception:
                pass
        logger.info("Provider referral bonus: +%s to %s and %s",
                    PROVIDER_REFERRAL_BONUS_HOURS, provider_id, referrer_id)
    except Exception as ex:
        logger.warning("provider referral bonus failed: %s", ex)


async def _reverse_order_points(booking_id: str):
    """Reverse points for a cancelled/refunded order that had already earned points."""
    try:
        b = await db.bookings.find_one({"booking_id": booking_id}, {"_id": 0})
        if not b or not b.get("loyalty_awarded"):
            return
        client_id = b.get("client_id")
        pts = int(b.get("loyalty_points") or 0)
        amount = float(b.get("loyalty_amount") or 0)
        await db.bookings.update_one({"booking_id": booking_id}, {"$set": {"loyalty_awarded": False}})
        if client_id and amount > 0:
            await db.users.update_one({"user_id": client_id}, {"$inc": {"lifetime_spent": -amount}})
        if client_id and pts > 0:
            await _award_points(client_id, -pts, "reversal", booking_id, "Points reversed — order cancelled")
            await _process_referral_progress(client_id, amount, direction=-1)
    except Exception as ex:
        logger.warning("loyalty reversal failed for %s: %s", booking_id, ex)


async def _loyalty_next_tier(points: int) -> Optional[Dict[str, Any]]:
    for t in GIFT_CARD_TIERS:
        if points < t["points"]:
            return {"value": t["value"], "points_needed": t["points"], "points_to_go": t["points"] - points}
    return None  # already past the top tier


@api_router.get("/loyalty/balance")
async def loyalty_balance(current_user: User = Depends(get_current_user)):
    u = await db.users.find_one({"user_id": current_user.user_id}, {"_id": 0, "balance_points": 1, "lifetime_spent": 1, "referral_code": 1})
    points = int((u or {}).get("balance_points") or 0)
    code = (u or {}).get("referral_code") or await _ensure_referral_code(current_user.user_id)
    return {
        "balance_points": points,
        "balance_usd": round(points * LOYALTY_POINT_VALUE_USD, 2),
        "lifetime_spent": round(float((u or {}).get("lifetime_spent") or 0), 2),
        "next_tier": await _loyalty_next_tier(points),
        "tiers": [{**t, "usd": round(t["points"] * LOYALTY_POINT_VALUE_USD, 2), "can_redeem": points >= t["points"]} for t in GIFT_CARD_TIERS],
        "referral_code": code,
        "referral_link": f"https://ono-fix.com/register?ref={code}",
        "point_value_usd": LOYALTY_POINT_VALUE_USD,
    }


@api_router.get("/loyalty/transactions")
async def loyalty_transactions(current_user: User = Depends(get_current_user), limit: int = 50):
    txns = await db.points_transactions.find({"user_id": current_user.user_id}, {"_id": 0}).sort("created_at", -1).limit(min(100, max(1, limit))).to_list(100)
    return {"transactions": txns}


@api_router.post("/loyalty/referrals/generate")
async def loyalty_generate_code(current_user: User = Depends(get_current_user)):
    code = await _ensure_referral_code(current_user.user_id)
    return {"referral_code": code, "referral_link": f"https://ono-fix.com/register?ref={code}"}


@api_router.get("/loyalty/referrals/stats")
async def loyalty_referral_stats(current_user: User = Depends(get_current_user)):
    refs = await db.referrals.find({"referrer_id": current_user.user_id}, {"_id": 0}).to_list(500)
    active = [r for r in refs if r.get("status") == "active"]
    code = await _ensure_referral_code(current_user.user_id)
    return {
        "referred_count": len(refs),
        "active_count": len(active),
        "points_earned": len(active) * REFERRAL_BONUS_POINTS,
        "usd_earned": round(len(active) * REFERRAL_BONUS_POINTS * LOYALTY_POINT_VALUE_USD, 2),
        "referral_code": code,
        "referral_link": f"https://ono-fix.com/register?ref={code}",
    }


@api_router.get("/loyalty/gift-cards/history")
async def loyalty_gift_card_history(current_user: User = Depends(get_current_user)):
    cards = await db.gift_cards.find({"user_id": current_user.user_id}, {"_id": 0}).sort("created_at", -1).to_list(100)
    return {"gift_cards": cards}


GIFTBIT_DEFAULT_BRAND = "visavirtualus"  # Visa Incentive Virtual Card


def _giftbit_base_url(env: Optional[str]) -> str:
    return "https://api.giftbit.com/papi/v1" if (env or "").lower() == "production" else "https://api-testbed.giftbit.com/papi/v1"


async def _giftbit_send_gift(keys: Dict[str, Any], email: str, name: str, value_usd: int, campaign_id: str) -> Dict[str, Any]:
    """Send a gift card via Giftbit. Raises on any failure. campaign_id is the idempotency key."""
    api_key = keys.get("giftbit_api_key")
    if not api_key:
        raise HTTPException(status_code=503, detail="Rewards are not configured yet. Please try again later.")
    brand = keys.get("giftbit_default_brand") or GIFTBIT_DEFAULT_BRAND
    parts = (name or "Ono-Fix Customer").strip().split(" ", 1)
    firstname = parts[0] or "Ono-Fix"
    lastname = parts[1] if len(parts) > 1 else "Customer"
    body = {
        "id": campaign_id,
        "price_in_cents": int(value_usd) * 100,
        "brand_codes": [brand],
        "delivery_type": "GIFTBIT_EMAIL",
        "subject": f"Your ${value_usd} Ono-Fix reward is here! 🎁",
        "message": "Thank you for being an Ono-Fix customer. Enjoy your gift card!",
        "contacts": [{"email": email, "firstname": firstname, "lastname": lastname}],
    }
    url = f"{_giftbit_base_url(keys.get('giftbit_environment'))}/campaign"
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.post(url, headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}, json=body)
    try:
        data = resp.json()
    except Exception:
        data = {}
    if resp.status_code != 200 or (data.get("campaign") or {}).get("contacts_failure_count", 0) > 0:
        logger.error("Giftbit campaign failed [%s]: %s", resp.status_code, str(data)[:400])
        raise HTTPException(status_code=502, detail="The gift-card provider could not process this right now. Your points were not spent.")
    return data.get("campaign") or {}


@api_router.post("/loyalty/gift-cards/redeem")
async def loyalty_redeem_gift_card(payload: Dict[str, Any] = Body(...), current_user: User = Depends(get_current_user)):
    """Redeem points for a gift card. When Giftbit is ENABLED the card is issued
    automatically via the Giftbit API. When Giftbit is DISABLED the request is
    queued for MANUAL fulfillment: admins are alerted (email + Telegram), an admin
    later enters the purchased gift-card code in the panel, and Ono-Fix then emails
    + texts the code to the client."""
    value = int(payload.get("value") or 0)
    tier = next((t for t in GIFT_CARD_TIERS if t["value"] == value), None)
    if not tier:
        raise HTTPException(status_code=400, detail=f"Invalid gift-card value. Minimum redemption is ${MIN_REDEEM_USD}.")

    keys = await _get_integration_keys()
    giftbit_auto = bool(keys.get("enable_giftbit") and keys.get("giftbit_api_key"))

    pts = int(tier["points"])
    # Atomically deduct points only if the balance is sufficient (prevents races / negative balance)
    deducted = await db.users.find_one_and_update(
        {"user_id": current_user.user_id, "balance_points": {"$gte": pts}},
        {"$inc": {"balance_points": -pts}},
    )
    if not deducted:
        cur = int((await db.users.find_one({"user_id": current_user.user_id}, {"_id": 0, "balance_points": 1}) or {}).get("balance_points") or 0)
        raise HTTPException(status_code=400, detail=f"Not enough points. You need {max(0, pts - cur)} more.")

    card_id = f"gc_{uuid.uuid4().hex[:14]}"
    email = current_user.email
    phone = deducted.get("phone") or getattr(current_user, "phone", None)
    name = getattr(current_user, "name", "") or deducted.get("name") or ""
    now = datetime.now(timezone.utc)
    await db.gift_cards.insert_one({
        "card_id": card_id, "user_id": current_user.user_id, "value": value,
        "points_cost": pts, "recipient_email": email, "recipient_phone": phone,
        "recipient_name": name,
        "status": "pending", "fulfillment": "auto" if giftbit_auto else "manual",
        "giftbit_campaign_id": None, "created_at": now,
    })
    await db.points_transactions.insert_one({
        "txn_id": f"pts_{uuid.uuid4().hex[:12]}", "user_id": current_user.user_id,
        "amount": -pts, "source": "redemption", "reference_id": card_id,
        "description": f"Redeemed {pts} points for a ${value} gift card", "created_at": now,
    })

    # ── MANUAL fulfillment path (Giftbit disabled) ──
    if not giftbit_auto:
        await db.gift_cards.update_one({"card_id": card_id}, {"$set": {"status": "requested"}})
        alert = (f"New gift-card redemption request\n"
                 f"Client: {name or 'N/A'} ({email})\n"
                 f"Amount: ${value} ({pts} points)\n"
                 f"Request ID: {card_id}\n"
                 f"Buy the card and enter its code in Admin → Rewards requests.")
        asyncio.create_task(_notify_admins("💳 Gift-card redemption request", alert))
        try:
            await notify_user(current_user.user_id, "gift_card_requested", "Redemption request received 🎁",
                              f"We received your ${value} gift-card request. We'll email and text your code shortly.",
                              related_id=card_id, related_type="gift_card", channels=["inapp", "push", "email"])
        except Exception:
            pass
        return {"success": True, "card_id": card_id, "value": value, "status": "requested",
                "manual": True, "recipient_email": email,
                "message": f"Your ${value} redemption request was received. We'll send your gift-card code to {email} shortly."}

    # ── AUTO fulfillment path (Giftbit) ──
    try:
        campaign = await _giftbit_send_gift(keys, email, name, value, card_id)
    except HTTPException:
        # Refund points on provider failure
        await db.users.update_one({"user_id": current_user.user_id}, {"$inc": {"balance_points": pts}})
        await db.gift_cards.update_one({"card_id": card_id}, {"$set": {"status": "failed"}})
        await db.points_transactions.insert_one({
            "txn_id": f"pts_{uuid.uuid4().hex[:12]}", "user_id": current_user.user_id,
            "amount": pts, "source": "reversal", "reference_id": card_id,
            "description": "Refund — gift card could not be issued", "created_at": datetime.now(timezone.utc),
        })
        raise

    await db.gift_cards.update_one(
        {"card_id": card_id},
        {"$set": {"status": "delivered", "giftbit_campaign_id": campaign.get("uuid"), "delivered_at": datetime.now(timezone.utc)}},
    )
    try:
        await notify_user(current_user.user_id, "gift_card_sent", "Gift card on its way 🎁",
                          f"Your ${value} gift card was sent to {email}. Check your inbox!",
                          related_id=card_id, related_type="gift_card", channels=["inapp", "push", "email"])
    except Exception:
        pass
    return {"success": True, "card_id": card_id, "value": value, "recipient_email": email,
            "message": f"Your ${value} gift card was sent to {email}."}


@api_router.get("/admin/loyalty/redemptions")
async def admin_list_redemptions(status: Optional[str] = None, current_user: User = Depends(require_admin)):
    """List gift-card redemption requests (manual fulfillment). Optional ?status=requested."""
    q: Dict[str, Any] = {}
    if status:
        q["status"] = status
    cards = await db.gift_cards.find(q, {"_id": 0}).sort("created_at", -1).to_list(300)
    # attach light user info
    uids = list({c.get("user_id") for c in cards if c.get("user_id")})
    users = {u["user_id"]: u for u in await db.users.find(
        {"user_id": {"$in": uids}}, {"_id": 0, "user_id": 1, "name": 1, "email": 1, "phone": 1}).to_list(500)}
    for c in cards:
        u = users.get(c.get("user_id")) or {}
        c["client_name"] = c.get("recipient_name") or u.get("name")
        c["client_email"] = c.get("recipient_email") or u.get("email")
        c["client_phone"] = c.get("recipient_phone") or u.get("phone")
    counts = {
        "requested": sum(1 for c in cards if c.get("status") == "requested"),
        "delivered": sum(1 for c in cards if c.get("status") == "delivered"),
    }
    return {"redemptions": cards, "counts": counts}


@api_router.post("/admin/loyalty/redemptions/{card_id}/fulfill")
async def admin_fulfill_redemption(card_id: str, payload: Dict[str, Any] = Body(...), current_user: User = Depends(require_admin)):
    """Admin enters the purchased gift-card code; Ono-Fix emails + texts it to the client."""
    code = (payload.get("code") or "").strip()
    if not code:
        raise HTTPException(status_code=422, detail="Gift-card code is required")
    brand = (payload.get("brand") or "").strip()
    note = (payload.get("note") or "").strip()
    card = await db.gift_cards.find_one({"card_id": card_id}, {"_id": 0})
    if not card:
        raise HTTPException(status_code=404, detail="Redemption not found")
    if card.get("status") == "delivered":
        raise HTTPException(status_code=400, detail="This redemption is already fulfilled")

    now = datetime.now(timezone.utc)
    await db.gift_cards.update_one({"card_id": card_id}, {"$set": {
        "status": "delivered", "code": code, "brand": brand or None, "admin_note": note or None,
        "fulfilled_by": current_user.user_id, "delivered_at": now,
    }})

    value = card.get("value")
    email = card.get("recipient_email")
    phone = card.get("recipient_phone")
    brand_txt = f" ({brand})" if brand else ""
    msg_body = (f"Your ${value} Ono-Fix gift card{brand_txt} is here!\n"
                f"Gift card code: {code}\n"
                + (f"Note: {note}\n" if note else "")
                + "Thank you for using Ono-Fix.")

    email_sent = False
    if email:
        email_sent = await _send_email_now(email, f"Your ${value} Ono-Fix gift card 🎁", msg_body)
    sms_sent = False
    if phone:
        sms_ok, _ = await _send_sms_now(phone, f"Ono-Fix: your ${value} gift card code is {code}. Enjoy!")
        sms_sent = bool(sms_ok)
    try:
        await notify_user(card["user_id"], "gift_card_delivered", "Your gift card is here 🎁",
                          f"Your ${value} gift-card code: {code}",
                          related_id=card_id, related_type="gift_card", channels=["inapp", "push"])
    except Exception:
        pass
    return {"ok": True, "card_id": card_id, "email_sent": email_sent, "sms_sent": sms_sent}


@api_router.post("/admin/loyalty/redemptions/{card_id}/reject")
async def admin_reject_redemption(card_id: str, payload: Dict[str, Any] = Body(default={}), current_user: User = Depends(require_admin)):
    """Reject a redemption request and REFUND the client's points."""
    card = await db.gift_cards.find_one({"card_id": card_id}, {"_id": 0})
    if not card:
        raise HTTPException(status_code=404, detail="Redemption not found")
    if card.get("status") in ("delivered", "rejected"):
        raise HTTPException(status_code=400, detail=f"Cannot reject a {card.get('status')} redemption")
    reason = (payload.get("reason") or "").strip() or "Request could not be fulfilled"
    pts = int(card.get("points_cost") or 0)
    now = datetime.now(timezone.utc)
    await db.users.update_one({"user_id": card["user_id"]}, {"$inc": {"balance_points": pts}})
    await db.gift_cards.update_one({"card_id": card_id}, {"$set": {"status": "rejected", "reject_reason": reason, "rejected_at": now}})
    await db.points_transactions.insert_one({
        "txn_id": f"pts_{uuid.uuid4().hex[:12]}", "user_id": card["user_id"],
        "amount": pts, "source": "reversal", "reference_id": card_id,
        "description": f"Refund — redemption rejected: {reason}", "created_at": now,
    })
    try:
        await notify_user(card["user_id"], "gift_card_rejected", "Redemption refunded",
                          f"Your ${card.get('value')} redemption was refunded ({pts} points returned). {reason}",
                          related_id=card_id, related_type="gift_card", channels=["inapp", "push", "email"])
    except Exception:
        pass
    return {"ok": True, "refunded_points": pts}


@api_router.post("/admin/loyalty/backfill")
async def admin_loyalty_backfill(payload: Dict[str, Any] = Body(default={}), current_user: User = Depends(require_admin)):
    """Award loyalty points for orders that were already PAID but never accrued
    (e.g. paid before the loyalty system launched). Idempotent — skips already-awarded orders.
    Optional body: {"client_email": "..."} to limit to one client."""
    q: Dict[str, Any] = {"$and": [
        {"$or": [{"payment_status": "paid"}, {"status": "paid"}]},
        {"$or": [{"loyalty_awarded": {"$exists": False}}, {"loyalty_awarded": {"$ne": True}}]},
    ]}
    email = (payload.get("client_email") or "").strip().lower()
    if email:
        u = await db.users.find_one({"email": {"$regex": f"^{re.escape(email)}$", "$options": "i"}}, {"_id": 0, "user_id": 1})
        if not u:
            raise HTTPException(status_code=404, detail="Client not found")
        q["$and"].append({"client_id": u["user_id"]})
    bookings = await db.bookings.find(q, {"_id": 0, "booking_id": 1}).to_list(5000)
    processed = 0
    for b in bookings:
        before = await db.bookings.find_one({"booking_id": b["booking_id"]}, {"_id": 0, "loyalty_awarded": 1})
        await _accrue_order_points(b["booking_id"], 0)
        after = await db.bookings.find_one({"booking_id": b["booking_id"]}, {"_id": 0, "loyalty_awarded": 1})
        if not (before or {}).get("loyalty_awarded") and (after or {}).get("loyalty_awarded"):
            processed += 1
    return {"scanned": len(bookings), "awarded": processed}


@api_router.post("/admin/loyalty/link-referral")
async def admin_link_referral(payload: Dict[str, Any] = Body(...), current_user: User = Depends(require_admin)):
    """Retroactively link a client to their referrer (when the referral link was missed at signup).
    Body: {"referred_email": "...", "referrer_code": "ONO..."}. Recomputes progress from the
    referred user's already-paid orders and awards the referrer bonus if the $100 threshold is met."""
    referred_email = (payload.get("referred_email") or "").strip().lower()
    referrer_code = (payload.get("referrer_code") or "").strip().upper()
    referred = await db.users.find_one({"email": {"$regex": f"^{re.escape(referred_email)}$", "$options": "i"}}, {"_id": 0, "user_id": 1})
    referrer = await db.users.find_one({"referral_code": referrer_code}, {"_id": 0, "user_id": 1})
    if not referred:
        raise HTTPException(status_code=404, detail="Referred client not found")
    if not referrer:
        raise HTTPException(status_code=404, detail="Referrer code not found")
    if referred["user_id"] == referrer["user_id"]:
        raise HTTPException(status_code=400, detail="A user cannot refer themselves")
    if await db.referrals.find_one({"referred_id": referred["user_id"]}):
        raise HTTPException(status_code=400, detail="This client is already linked to a referrer")
    # Sum the referred user's already-paid orders
    paid = await db.bookings.find({"client_id": referred["user_id"], "$or": [{"payment_status": "paid"}, {"status": "paid"}]},
                                  {"_id": 0, "loyalty_amount": 1, "final_price": 1}).to_list(5000)
    spent = round(sum(float(x.get("loyalty_amount") or x.get("final_price") or 0) for x in paid), 2)
    await db.users.update_one({"user_id": referred["user_id"]}, {"$set": {"referred_by": referrer["user_id"]}})
    ref_id = f"ref_{uuid.uuid4().hex[:12]}"
    await db.referrals.insert_one({
        "referral_id": ref_id, "referrer_id": referrer["user_id"], "referred_id": referred["user_id"],
        "total_spent": 0.0, "status": "pending", "bonus_awarded": False, "created_at": datetime.now(timezone.utc),
    })
    if spent > 0:
        await _process_referral_progress(referred["user_id"], spent, direction=1)
    ref = await db.referrals.find_one({"referral_id": ref_id}, {"_id": 0})
    return {"linked": True, "referred_total_spent": spent, "status": ref.get("status"), "bonus_awarded": ref.get("bonus_awarded")}




def _blog_safe_name(name: Optional[str]) -> str:
    """Return a display name that never exposes an email or other contact info."""
    n = (name or "").strip()
    if not n or "@" in n:
        return "Ono-Fix user"
    return n


async def _resolve_blog_author_names(docs: List[Dict[str, Any]]):
    """Overwrite each doc's author_name with the author's current profile name.
    Guarantees no email/contact info is ever shown (fixes legacy posts that stored the email)."""
    ids = list({d.get("author_id") for d in docs if d.get("author_id")})
    names: Dict[str, str] = {}
    if ids:
        users = await db.users.find(
            {"user_id": {"$in": ids}}, {"_id": 0, "user_id": 1, "name": 1}
        ).to_list(len(ids))
        names = {u["user_id"]: (u.get("name") or "").strip() for u in users}
    for d in docs:
        real = names.get(d.get("author_id"), "")
        if real and "@" not in real:
            d["author_name"] = real
        else:
            d["author_name"] = _blog_safe_name(d.get("author_name"))



@api_router.get("/blog/posts")
async def list_blog_posts(
    request: Request,
    limit: int = 20,
    offset: int = 0,
    category: Optional[str] = None,
    author_id: Optional[str] = None,
    author_role: Optional[str] = None,
    pinned_first: bool = True,
):
    """Public feed of blog posts. Auth optional — anonymous users can read."""
    q: Dict[str, Any] = {"is_published": True}
    if category:
        q["category"] = category
    if author_id:
        q["author_id"] = author_id
    if author_role:
        q["author_role"] = author_role

    sort_order = [("is_pinned", -1), ("created_at", -1)] if pinned_first else [("created_at", -1)]
    # List view: no full article HTML and a short description (the article page loads the rest).
    posts = await db.blog_posts.aggregate([
        {"$match": q}, {"$sort": dict(sort_order)},
        {"$skip": max(0, offset)}, {"$limit": min(50, max(1, limit))},
        {"$project": {"_id": 0, "content_html": 0}},
        {"$addFields": {"description": {"$substrCP": [{"$ifNull": ["$description", ""]}, 0, 600]}}},
    ]).to_list(50)

    # Add liked_by_me flag for the requesting user (if logged in)
    me_id: Optional[str] = None
    try:
        auth = request.headers.get("authorization", "")
        if auth.startswith("Bearer "):
            token = auth[7:]
            sess = await db.user_sessions.find_one({"session_token": token}, {"_id": 0, "user_id": 1})
            if sess:
                me_id = sess.get("user_id")
    except Exception:
        me_id = None

    if me_id and posts:
        post_ids = [p["post_id"] for p in posts]
        liked = await db.blog_likes.find(
            {"user_id": me_id, "post_id": {"$in": post_ids}}, {"_id": 0, "post_id": 1}
        ).to_list(len(post_ids))
        liked_set = {l["post_id"] for l in liked}
        for p in posts:
            p["liked_by_me"] = p["post_id"] in liked_set
    else:
        for p in posts:
            p["liked_by_me"] = False

    total = await db.blog_posts.count_documents(q)
    await _resolve_blog_author_names(posts)
    return {"posts": posts, "total": total, "offset": offset, "limit": limit}


@api_router.post("/blog/posts")
async def create_blog_post(data: BlogPostCreate, current_user: User = Depends(get_current_user)):
    """Any logged-in user (client/provider/admin) can create a post."""
    title = (data.title or "").strip()
    description = (data.description or "").strip()
    if len(title) < 3 or len(title) > 200:
        raise HTTPException(status_code=422, detail="Title: 3–200 characters")
    if len(description) < 10 or len(description) > 5000:
        raise HTTPException(status_code=422, detail="Description: 10–5000 characters")
    if data.images and len(data.images) > 10:
        raise HTTPException(status_code=422, detail="No more than 10 images")

    post = BlogPost(
        post_id=f"post_{uuid.uuid4().hex[:12]}",
        author_id=current_user.user_id,
        author_role=current_user.role.value if hasattr(current_user.role, "value") else str(current_user.role),
        author_name=_blog_safe_name(getattr(current_user, "name", None)),
        author_avatar=getattr(current_user, "picture", None),
        title=title,
        description=description,
        images=[img for img in (data.images or []) if isinstance(img, str)],
        tags=[t.strip().lower() for t in (data.tags or []) if t and t.strip()][:10],
        category=(data.category or "").strip() or None,
        booking_id=data.booking_id,
    )
    await db.blog_posts.insert_one(post.dict())
    return post.dict()


@api_router.get("/blog/posts/{post_id}")
async def get_blog_post(post_id: str, request: Request):
    post = await db.blog_posts.find_one({"post_id": post_id, "is_published": True}, {"_id": 0})
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    # Pull last 50 comments
    comments = await db.blog_comments.find({"post_id": post_id}, {"_id": 0}).sort("created_at", -1).limit(50).to_list(50)
    # liked_by_me
    try:
        auth = request.headers.get("authorization", "")
        if auth.startswith("Bearer "):
            sess = await db.user_sessions.find_one({"session_token": auth[7:]}, {"_id": 0, "user_id": 1})
            if sess:
                liked = await db.blog_likes.find_one(
                    {"post_id": post_id, "user_id": sess["user_id"]}, {"_id": 0}
                )
                post["liked_by_me"] = bool(liked)
    except Exception:
        pass
    post["comments"] = comments
    await _resolve_blog_author_names([post])
    await _resolve_blog_author_names(comments)
    cat_id, skill, who, cat = await _article_topic(post)
    post["cta"] = {"category_id": cat_id, "skill": skill, "who": who, "category_name": (cat or {}).get("name")}
    return post


@api_router.post("/blog/posts/{post_id}/like")
async def toggle_blog_like(post_id: str, current_user: User = Depends(get_current_user)):
    """Toggle like. Returns the new state and updated counter."""
    post = await db.blog_posts.find_one({"post_id": post_id}, {"_id": 0})
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    existing = await db.blog_likes.find_one({"post_id": post_id, "user_id": current_user.user_id})
    if existing:
        await db.blog_likes.delete_one({"_id": existing["_id"]})
        new_count = max(0, int(post.get("likes_count", 0)) - 1)
        await db.blog_posts.update_one({"post_id": post_id}, {"$set": {"likes_count": new_count}})
        return {"liked": False, "likes_count": new_count}
    else:
        await db.blog_likes.insert_one({
            "post_id": post_id,
            "user_id": current_user.user_id,
            "created_at": datetime.now(timezone.utc),
        })
        new_count = int(post.get("likes_count", 0)) + 1
        await db.blog_posts.update_one({"post_id": post_id}, {"$set": {"likes_count": new_count}})
        # Notify author (skip if author == liker)
        if post.get("author_id") and post["author_id"] != current_user.user_id:
            try:
                liker = getattr(current_user, "full_name", None) or getattr(current_user, "username", None) or "Someone"
                await notify_user(
                    post["author_id"],
                    "blog_like",
                    "New like",
                    f"{liker} liked your post \"{post.get('title','')[:80]}\"",
                    related_id=post_id,
                    related_type="blog_post",
                    channels=["inapp", "push"],
                )
            except Exception:
                pass
        return {"liked": True, "likes_count": new_count}


@api_router.post("/blog/posts/{post_id}/comments")
async def add_blog_comment(
    post_id: str,
    data: BlogCommentCreate,
    current_user: User = Depends(get_current_user),
):
    post = await db.blog_posts.find_one({"post_id": post_id}, {"_id": 0})
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    text = (data.text or "").strip()
    if len(text) < 1 or len(text) > 2000:
        raise HTTPException(status_code=422, detail="Comment: 1–2000 characters")
    comment = BlogComment(
        comment_id=f"cmt_{uuid.uuid4().hex[:12]}",
        post_id=post_id,
        author_id=current_user.user_id,
        author_name=_blog_safe_name(getattr(current_user, "name", None)),
        author_avatar=getattr(current_user, "picture", None),
        text=text,
    )
    await db.blog_comments.insert_one(comment.dict())
    new_count = int(post.get("comments_count", 0)) + 1
    await db.blog_posts.update_one({"post_id": post_id}, {"$set": {"comments_count": new_count}})
    # Notify author
    if post.get("author_id") and post["author_id"] != current_user.user_id:
        try:
            await notify_user(
                post["author_id"],
                "blog_comment",
                "New comment",
                f"{comment.author_name}: {text[:80]}",
                related_id=post_id,
                related_type="blog_post",
                channels=["inapp", "push"],
            )
        except Exception:
            pass
    return comment.dict()


@api_router.put("/blog/posts/{post_id}")
async def update_blog_post(post_id: str, data: BlogPostUpdate, current_user: User = Depends(get_current_user)):
    """Author, admin, or moderator can edit a post."""
    post = await db.blog_posts.find_one({"post_id": post_id}, {"_id": 0})
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    role = current_user.role.value if hasattr(current_user.role, "value") else str(current_user.role)
    is_mod = role in ("admin", "moderator")
    if post["author_id"] != current_user.user_id and not is_mod:
        raise HTTPException(status_code=403, detail="Only the author, an admin or a moderator can edit")

    update: Dict[str, Any] = {}
    if data.title is not None:
        title = data.title.strip()
        if len(title) < 3 or len(title) > 200:
            raise HTTPException(status_code=422, detail="Title: 3–200 characters")
        update["title"] = title
    if data.description is not None:
        description = data.description.strip()
        if len(description) < 10 or len(description) > 5000:
            raise HTTPException(status_code=422, detail="Description: 10–5000 characters")
        update["description"] = description
    if data.images is not None:
        if len(data.images) > 10:
            raise HTTPException(status_code=422, detail="No more than 10 images")
        update["images"] = [img for img in data.images if isinstance(img, str)]
    if data.tags is not None:
        update["tags"] = [t.strip().lower() for t in data.tags if t and t.strip()][:10]
    if data.category is not None:
        update["category"] = data.category.strip() or None
    if not update:
        raise HTTPException(status_code=422, detail="Nothing to update")
    update["updated_at"] = datetime.now(timezone.utc)
    await db.blog_posts.update_one({"post_id": post_id}, {"$set": update})
    return await db.blog_posts.find_one({"post_id": post_id}, {"_id": 0})


@api_router.post("/blog/posts/{post_id}/pin")
async def pin_blog_post(post_id: str, current_user: User = Depends(require_admin_or_moderator)):
    """Admin/moderator pins or unpins a post to the top of the feed."""
    post = await db.blog_posts.find_one({"post_id": post_id}, {"_id": 0})
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    new_state = not bool(post.get("is_pinned"))
    await db.blog_posts.update_one(
        {"post_id": post_id},
        {"$set": {"is_pinned": new_state, "updated_at": datetime.now(timezone.utc)}},
    )
    return {"post_id": post_id, "is_pinned": new_state}


@api_router.delete("/blog/posts/{post_id}")
async def delete_blog_post(post_id: str, current_user: User = Depends(get_current_user)):
    post = await db.blog_posts.find_one({"post_id": post_id}, {"_id": 0})
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    role = current_user.role.value if hasattr(current_user.role, "value") else str(current_user.role)
    if post["author_id"] != current_user.user_id and role not in ("admin", "moderator"):
        raise HTTPException(status_code=403, detail="Only the author, an admin or a moderator can delete")
    await db.blog_posts.delete_one({"post_id": post_id})
    await db.blog_likes.delete_many({"post_id": post_id})
    await db.blog_comments.delete_many({"post_id": post_id})
    return {"ok": True}


# ==================== END BLOG ====================


@api_router.get("/push/vapid-public-key")
async def get_vapid_public_key():
    """Public endpoint — browsers fetch this to subscribe to push.
    Returns the VAPID public key set by admin in Integration Keys."""
    doc = await db.integration_keys.find_one({"setting_id": "integration_keys"}, {"_id": 0}) or {}
    pub = doc.get("vapid_public_key")
    if not pub:
        raise HTTPException(status_code=503, detail="Push notifications not configured")
    return {"public_key": pub}


@api_router.post("/push/subscribe")
async def push_subscribe(
    payload: Dict[str, Any] = Body(...),
    current_user: User = Depends(get_current_user)
):
    """Browser registers its PushSubscription. Idempotent by endpoint."""
    endpoint = payload.get("endpoint")
    keys = payload.get("keys") or {}
    p256dh = keys.get("p256dh")
    auth = keys.get("auth")
    if not endpoint or not p256dh or not auth:
        raise HTTPException(status_code=422, detail="endpoint, keys.p256dh, keys.auth are required")
    doc = {
        "user_id": current_user.user_id,
        "endpoint": endpoint,
        "p256dh": p256dh,
        "auth": auth,
        "user_agent": payload.get("user_agent"),
        "updated_at": datetime.now(timezone.utc),
    }
    await db.push_subscriptions.update_one(
        {"endpoint": endpoint},
        {"$set": doc, "$setOnInsert": {"created_at": datetime.now(timezone.utc)}},
        upsert=True,
    )
    return {"ok": True}


@api_router.delete("/push/subscribe")
async def push_unsubscribe(
    payload: Dict[str, Any] = Body(...),
    current_user: User = Depends(get_current_user)
):
    endpoint = payload.get("endpoint")
    if not endpoint:
        raise HTTPException(status_code=422, detail="endpoint is required")
    await db.push_subscriptions.delete_one({"endpoint": endpoint, "user_id": current_user.user_id})
    return {"ok": True}


@api_router.post("/push/test")
async def push_test_self(current_user: User = Depends(get_current_user)):
    """Send a test push to the current user — useful for diagnosing setup."""
    sent = await _send_web_push(
        current_user.user_id,
        "Ono-Fix — test",
        "If you see this — push works ✅",
        "/",
    )
    subs = await db.push_subscriptions.count_documents({"user_id": current_user.user_id})
    return {"sent": sent, "subscriptions": subs}


@api_router.get("/admin/email-diagnostics")
async def admin_email_diagnostics(current_user: User = Depends(require_admin_or_support)):
    """Admin: check the stored email credentials against Resend and SendGrid.
    Returns the provider answer plus safe key details (no secret values)."""
    keys = await _get_integration_keys()
    rk = (keys.get("resend_api_key") or "")
    sk = (keys.get("sendgrid_api_key") or "")
    out: Dict[str, Any] = {
        "email_provider": keys.get("email_provider") or "resend",
        "resend_from_email": keys.get("resend_from_email"),
        "sendgrid_from_email": keys.get("sendgrid_from_email"),
        "resend_key": {
            "length": len(rk),
            "prefix": rk[:4],
            "has_space": any(c.isspace() for c in rk),
            "has_mask_char": "•" in rk,
        },
        "sendgrid_key": {
            "length": len(sk),
            "prefix": sk[:3],
            "has_space": any(c.isspace() for c in sk),
        },
    }
    if rk:
        try:
            async with httpx.AsyncClient(timeout=15.0) as http:
                r = await http.get(
                    "https://api.resend.com/domains",
                    headers={"Authorization": f"Bearer {rk}"},
                )
            out["resend_api"] = {"status": r.status_code, "body": (r.text or "")[:600]}
        except Exception as e:
            out["resend_api"] = {"error": str(e)}
    if sk:
        try:
            async with httpx.AsyncClient(timeout=15.0) as http:
                r = await http.get(
                    "https://api.sendgrid.com/v3/scopes",
                    headers={"Authorization": f"Bearer {sk}"},
                )
            body_txt = r.text or ""
            out["sendgrid_api"] = {
                "status": r.status_code,
                "can_send_mail": '"mail.send"' in body_txt,
                "body": body_txt[:400],
            }
        except Exception as e:
            out["sendgrid_api"] = {"error": str(e)}
        try:
            async with httpx.AsyncClient(timeout=15.0) as http:
                r2 = await http.get(
                    "https://api.sendgrid.com/v3/verified_senders",
                    headers={"Authorization": f"Bearer {sk}"},
                )
            if r2.status_code == 200:
                data = r2.json() or {}
                results = data.get("results") or []
                out["sendgrid_verified_senders"] = [
                    {"from_email": s.get("from_email"), "verified": s.get("verified"), "nickname": s.get("nickname")}
                    for s in results
                ][:20]
            else:
                out["sendgrid_verified_senders"] = {"status": r2.status_code, "body": (r2.text or "")[:200]}
        except Exception as e:
            out["sendgrid_verified_senders"] = {"error": str(e)}
    return out


@api_router.get("/admin/integration-keys")
async def get_integration_keys(current_user: User = Depends(require_admin)):
    """Admin: return masked integration keys + feature toggles."""
    doc = await db.integration_keys.find_one({"setting_id": "integration_keys"}, {"_id": 0}) or {}
    out = {}
    secret_fields = {
        "sendgrid_api_key", "resend_api_key", "stripe_secret_key", "stripe_webhook_secret",
        "twilio_auth_token", "plivo_auth_token", "vapid_private_key", "telegram_bot_token", "telegram_webhook_secret", "finix_api_password", "giftbit_api_key", "infobip_api_key",
    }
    for k in IntegrationKeysUpdate.model_fields.keys():
        v = doc.get(k)
        if k in secret_fields and isinstance(v, str):
            out[k] = _mask(v)
            out[k + "_set"] = bool(v)
        else:
            out[k] = v
    # Sensible defaults so the UI shows "usd" instead of an empty input
    if not out.get("stripe_currency"):
        out["stripe_currency"] = "usd"
    if not out.get("support_email"):
        out["support_email"] = "Nexus.ss.llc@gmail.com"
    if not out.get("email_provider"):
        out["email_provider"] = "resend"
    # Infobip SMS defaults (so the panel is pre-filled and works out of the box)
    if not out.get("sms_provider"):
        out["sms_provider"] = "infobip"
    if not out.get("infobip_base_url"):
        out["infobip_base_url"] = INFOBIP_DEFAULT_BASE_URL
    if not out.get("infobip_sender"):
        out["infobip_sender"] = INFOBIP_DEFAULT_SENDER
    if not doc.get("infobip_api_key"):
        out["infobip_api_key"] = _mask(INFOBIP_DEFAULT_API_KEY)
        out["infobip_api_key_set"] = True
    return out


@api_router.put("/admin/integration-keys")
async def set_integration_keys(payload: IntegrationKeysUpdate, current_user: User = Depends(require_admin)):
    """Admin: update integration keys & feature toggles. Empty-string fields are ignored
    so admins can clear with explicit null but not accidentally with blank input."""
    data = payload.model_dump(exclude_unset=True)
    update = {}
    for k, v in data.items():
        if v == "":
            continue  # skip empties — must set None explicitly to clear
        if isinstance(v, str) and "•" in v:
            continue  # skip masked values so re-saving the form never corrupts a secret
        update[k] = v
    if not update:
        return {"ok": True, "updated": []}
    update["updated_at"] = datetime.now(timezone.utc)
    update["updated_by"] = current_user.user_id
    await db.integration_keys.update_one(
        {"setting_id": "integration_keys"},
        {"$set": update, "$setOnInsert": {"setting_id": "integration_keys", "created_at": datetime.now(timezone.utc)}},
        upsert=True,
    )
    return {"ok": True, "updated": list(update.keys())}


# ==================== EMAIL REPLIES -> CHAT (Resend Inbound) ====================

_EMAIL_ADDR_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")


def _extract_email(value: str) -> str:
    m = _EMAIL_ADDR_RE.search((value or "").strip())
    return m.group(0).lower() if m else ""


def _strip_html(html: str) -> str:
    txt = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", html or "")
    txt = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</li>", "\n", txt)
    txt = re.sub(r"<[^>]+>", " ", txt)
    txt = (txt.replace("&nbsp;", " ").replace("&amp;", "&").replace("&lt;", "<")
              .replace("&gt;", ">").replace("&quot;", '"').replace("&#39;", "'"))
    return re.sub(r"[ \t]+", " ", txt)


def _clean_email_reply(text: str) -> str:
    """Cut the quoted original message / quoted lines from an email reply."""
    t = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    for pat in (
        r"\nOn [^\n]{0,200} wrote:\s*\n",
        r"\n-{2,}\s*Original Message\s*-{2,}",
        r"\nFrom:\s*[^\n]+\n(?:Sent|Date):",
        r"\n_{5,}\s*\n",
    ):
        m = re.search(pat, t, flags=re.I)
        if m and m.start() > 0:
            t = t[:m.start()]
    lines = [ln.rstrip() for ln in t.split("\n") if not ln.lstrip().startswith(">")]
    t = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", t).strip()


@api_router.get("/admin/email-replies/status")
async def email_replies_status(current_user: User = Depends(require_admin)):
    """Admin: is the email-reply -> chat bridge connected?"""
    keys = await _get_integration_keys()
    return {
        "configured": bool((keys.get("chat_reply_address") or "").strip()),
        "reply_address": keys.get("chat_reply_address") or None,
        "webhook_id": keys.get("chat_reply_webhook_id") or None,
    }


@api_router.post("/admin/email-replies/setup")
async def email_replies_setup(current_user: User = Depends(require_admin)):
    """Admin: connect client email replies to the site chat.
    Creates (via the stored Resend key) an inbox with a forwarding/receiving
    address and an `email.received` webhook pointing at /api/email/inbound.
    Chat emails then get Reply-To = that address, so a client's email reply is
    saved as a chat message from that client."""
    keys = await _get_integration_keys()
    rk = (keys.get("resend_api_key") or "").strip()
    if not rk:
        raise HTTPException(status_code=400, detail="Add the Resend API key first (Integrations -> Resend).")
    base = (keys.get("app_base_url") or "").strip().rstrip("/") or "https://ono-fix.com"
    auth = {"Authorization": f"Bearer {rk}", "Content-Type": "application/json"}
    warnings: List[str] = []
    receiving = (keys.get("chat_reply_address") or "").strip()
    inbox_id = keys.get("chat_reply_inbox_id")
    if not receiving:
        from_domain = _extract_email(keys.get("resend_from_email") or "").split("@")[-1]
        domain = from_domain if from_domain and not from_domain.endswith("resend.dev") else "ono-fix.com"
        candidates = [f"{local}@{domain}" for local in ("replies", "chat-replies", "support-replies", "noreply-replies")]
        inbox = None
        try:
            async with httpx.AsyncClient(timeout=25.0) as http:
                # Reuse an inbox that already exists for this domain (idempotent).
                rl = await http.get("https://api.resend.com/inboxes", headers={"Authorization": f"Bearer {rk}"})
                if rl.status_code == 200:
                    for it in (rl.json() or {}).get("data") or []:
                        if (it.get("email_address") or "").lower() in candidates:
                            full = it
                            iid = it.get("id")
                            if iid:
                                rg = await http.get(f"https://api.resend.com/inboxes/{iid}", headers={"Authorization": f"Bearer {rk}"})
                                if rg.status_code == 200:
                                    full = {**it, **(rg.json() or {})}
                            if (full.get("receiving_address") or "").strip():
                                inbox = full
                                break
                if not inbox:
                    for addr in candidates:
                        r = await http.post(
                            "https://api.resend.com/inboxes", headers=auth,
                            json={"email_address": addr, "name": "Ono-Fix Chat Replies", "forwarding": True},
                        )
                        if r.status_code in (200, 201):
                            created = r.json() or {}
                            inbox = created
                            iid = created.get("id")
                            if not (created.get("receiving_address") or "").strip() and iid:
                                rg = await http.get(f"https://api.resend.com/inboxes/{iid}", headers={"Authorization": f"Bearer {rk}"})
                                if rg.status_code == 200:
                                    inbox = {**created, **(rg.json() or {})}
                            break
                        warnings.append(f"inbox {addr}: {r.status_code} {(r.text or '')[:180]}")
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Resend request failed: {e}")
        if not inbox or not (inbox.get("receiving_address") or "").strip():
            raise HTTPException(
                status_code=400,
                detail="Could not create the Resend inbox: " + ("; ".join(warnings) or "no receiving address returned"),
            )
        receiving = (inbox.get("receiving_address") or "").strip()
        inbox_id = inbox.get("id")
    webhook_id = keys.get("chat_reply_webhook_id")
    endpoint_url = f"{base}/api/email/inbound"
    try:
        async with httpx.AsyncClient(timeout=25.0) as http:
            if not webhook_id:
                rl = await http.get("https://api.resend.com/webhooks", headers={"Authorization": f"Bearer {rk}"})
                if rl.status_code == 200:
                    for w in (rl.json() or {}).get("data") or []:
                        if (w.get("endpoint") or "").rstrip("/") == endpoint_url:
                            webhook_id = w.get("id")
                            break
            if not webhook_id:
                rw = await http.post(
                    "https://api.resend.com/webhooks", headers=auth,
                    json={"endpoint": endpoint_url, "events": ["email.received"]},
                )
                if rw.status_code in (200, 201):
                    webhook_id = (rw.json() or {}).get("id")
                else:
                    warnings.append(f"webhook: {rw.status_code} {(rw.text or '')[:180]}")
    except Exception as e:
        warnings.append(f"webhook: {e}")
    update = {
        "chat_reply_address": receiving,
        "chat_reply_inbox_id": inbox_id,
        "chat_reply_webhook_id": webhook_id,
        "updated_at": datetime.now(timezone.utc),
    }
    await db.integration_keys.update_one(
        {"setting_id": "integration_keys"},
        {"$set": update, "$setOnInsert": {"setting_id": "integration_keys", "created_at": datetime.now(timezone.utc)}},
        upsert=True,
    )
    return {
        "ok": True,
        "reply_address": receiving,
        "webhook_registered": bool(webhook_id),
        "warnings": warnings,
    }


@api_router.post("/email/inbound")
async def resend_email_inbound(request: Request):
    """Resend Inbound webhook (email.received). A client replied to a chat
    notification email -> store the reply as a chat message from that client
    and alert the admin."""
    try:
        payload = await request.json()
    except Exception:
        return {"ok": True}
    if not isinstance(payload, dict) or payload.get("type") != "email.received":
        return {"ok": True}
    data = payload.get("data") or {}
    email_id = data.get("email_id") or data.get("id")
    if not email_id:
        return {"ok": True}
    try:
        if await db.messages.find_one({"inbound_email_id": email_id}, {"_id": 0, "message_id": 1}):
            return {"ok": True, "duplicate": True}
        keys = await _get_integration_keys()
        rk = (keys.get("resend_api_key") or "").strip()
        if not rk:
            return {"ok": True}
        async with httpx.AsyncClient(timeout=25.0) as http:
            r = await http.get(
                f"https://api.resend.com/emails/receiving/{email_id}",
                headers={"Authorization": f"Bearer {rk}"},
            )
        if r.status_code != 200:
            logger.warning("Inbound email fetch failed %s: %s", r.status_code, (r.text or "")[:200])
            return {"ok": True}
        em = r.json() or {}
        sender_email = _extract_email(em.get("from") or data.get("from") or "")
        body = _clean_email_reply(em.get("text") or _strip_html(em.get("html") or ""))
        if not body:
            body = "(email reply without text)"
        body = body[:4000]
        user = None
        if sender_email:
            user = await db.users.find_one(_ci_email(sender_email), {"_id": 0, "user_id": 1, "name": 1, "role": 1})
        admin = await db.users.find_one({"role": "admin"}, {"_id": 0, "user_id": 1, "name": 1})
        if user and admin and user.get("user_id") != admin.get("user_id"):
            doc = {
                "message_id": f"message_{uuid.uuid4().hex[:12]}",
                "from_user_id": user["user_id"],
                "to_user_id": admin["user_id"],
                "booking_id": None,
                "text": body,
                "image_url": None,
                "read": False,
                "created_at": datetime.now(timezone.utc),
                "inbound_email_id": email_id,
            }
            await db.messages.insert_one(doc)
            sender_name = (user.get("name") or sender_email or "Client").strip()
            await notify_user(
                admin["user_id"], "chat_message",
                f"Email reply from {sender_name}",
                body[:300],
                related_id=user["user_id"], related_type="chat",
                channels=["inapp", "email", "telegram", "push"],
            )
            return {"ok": True, "saved": True}
        # Sender is not a registered user -> forward to the support inbox and
        # add an in-app notification so nothing is lost.
        se = (keys.get("support_email") or "Nexus.ss.llc@gmail.com").strip()
        asyncio.create_task(_send_email_now(se, f"Email reply from {sender_email or 'unknown'}", body[:5000]))
        if admin:
            try:
                await create_notification(
                    admin["user_id"], "email_reply",
                    f"Email reply from {sender_email or 'unknown'}", body[:300], None, None,
                )
            except Exception:
                pass
        return {"ok": True, "forwarded": True}
    except Exception as e:
        logger.warning("Inbound email handling failed: %s", e)
        return {"ok": True}


# ==================== TELEGRAM LINKING & WEBHOOK ====================

async def _telegram_get_me(token: str) -> Optional[dict]:
    try:
        async with httpx.AsyncClient(timeout=10.0) as http:
            r = await http.get(f"https://api.telegram.org/bot{token}/getMe")
        if r.status_code == 200 and r.json().get("ok"):
            return r.json()["result"]
    except Exception as e:
        logger.warning("Telegram getMe failed: %s", e)
    return None


@api_router.post("/telegram/link/start")
async def telegram_link_start(current_user: User = Depends(get_current_user)):
    """Generate a one-time code + deep link so the user can connect their
    Telegram. They tap the link, press Start, and the webhook stores chat_id."""
    keys = await _get_integration_keys()
    token = (keys.get("telegram_bot_token") or "").strip()
    if not token:
        raise HTTPException(status_code=400, detail="Telegram bot is not configured yet. Ask the admin to add the bot token.")
    username = (keys.get("telegram_bot_username") or "").strip()
    if not username:
        me = await _telegram_get_me(token)
        username = (me or {}).get("username") or ""
        if username:
            await db.integration_keys.update_one(
                {"setting_id": "integration_keys"},
                {"$set": {"telegram_bot_username": username}}, upsert=True,
            )
    if not username:
        raise HTTPException(status_code=400, detail="Could not resolve the bot username. Check the bot token.")
    code = secrets.token_urlsafe(6)
    await db.telegram_link_codes.delete_many({"user_id": current_user.user_id})
    await db.telegram_link_codes.insert_one({
        "code": code,
        "user_id": current_user.user_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    return {
        "code": code,
        "bot_username": username,
        "deep_link": f"https://t.me/{username}?start={code}",
    }


@api_router.get("/telegram/link/status")
async def telegram_link_status(current_user: User = Depends(get_current_user)):
    u = await db.users.find_one({"user_id": current_user.user_id}, {"_id": 0, "telegram_chat_id": 1})
    cid = (u or {}).get("telegram_chat_id")
    return {"connected": bool(cid), "chat_id": cid}


@api_router.post("/telegram/unlink")
async def telegram_unlink(current_user: User = Depends(get_current_user)):
    await db.users.update_one({"user_id": current_user.user_id}, {"$unset": {"telegram_chat_id": ""}})
    return {"ok": True, "connected": False}


async def _process_telegram_update(update: dict):
    """Shared handler for a Telegram update (used by both webhook and polling).
    Links a user's chat_id from a "/start <code>" payload or a bare pasted code."""
    msg = update.get("message") or update.get("edited_message") or {}
    text = (msg.get("text") or "").strip()
    chat = msg.get("chat") or {}
    chat_id = chat.get("id")
    if not chat_id:
        return
    code = ""
    if text.startswith("/start"):
        parts = text.split(maxsplit=1)
        code = parts[1].strip() if len(parts) > 1 else ""
    elif text and not text.startswith("/"):
        code = text.strip()
    if code:
        link = await db.telegram_link_codes.find_one({"code": code}, {"_id": 0})
        if link:
            await db.users.update_one(
                {"user_id": link["user_id"]},
                {"$set": {"telegram_chat_id": str(chat_id)}},
            )
            await db.telegram_link_codes.delete_many({"code": code})
            await send_telegram_notification(str(chat_id),
                "✅ <b>Connected!</b> You'll now receive Ono-Fix notifications here.")
            return
    if text.startswith("/start"):
        await send_telegram_notification(str(chat_id),
            "👋 Welcome to <b>Ono-Fix</b>. Open the app → Profile → Notifications → <b>Connect Telegram</b>, then paste the code shown there here in the chat.")


@api_router.post("/telegram/webhook/{secret}")
async def telegram_webhook(secret: str, request: Request):
    """Public endpoint Telegram calls (when a webhook is configured). Validates
    the shared secret, then delegates to the shared update handler."""
    keys = await _get_integration_keys()
    expected = (keys.get("telegram_webhook_secret") or "").strip()
    if not expected or secret != expected:
        raise HTTPException(status_code=403, detail="Invalid webhook secret")
    try:
        update = await request.json()
    except Exception:
        return {"ok": True}
    await _process_telegram_update(update)
    return {"ok": True}


@api_router.post("/admin/telegram/setup")
async def admin_telegram_setup(payload: Dict[str, Any] = Body(default={}), current_user: User = Depends(require_admin)):
    """Admin: verify the bot token, cache its username, generate a webhook secret
    and register the webhook. Provide `base_url` = the PUBLIC https URL of THIS
    backend (e.g. https://your-api.com). No trailing /api."""
    keys = await _get_integration_keys()
    token = (keys.get("telegram_bot_token") or "").strip()
    if not token:
        raise HTTPException(status_code=400, detail="Save the Telegram bot token first (Integrations panel).")
    me = await _telegram_get_me(token)
    if not me:
        raise HTTPException(status_code=400, detail="Invalid bot token — getMe failed.")
    username = me.get("username") or ""
    base_url = (payload.get("base_url") or "").strip().rstrip("/")
    if not base_url:
        raise HTTPException(status_code=422, detail="base_url is required (public https URL of this backend).")
    secret = (keys.get("telegram_webhook_secret") or "").strip() or secrets.token_urlsafe(16)
    webhook_url = f"{base_url}/api/telegram/webhook/{secret}"
    try:
        async with httpx.AsyncClient(timeout=15.0) as http:
            r = await http.post(
                f"https://api.telegram.org/bot{token}/setWebhook",
                json={"url": webhook_url, "allowed_updates": ["message", "edited_message"]},
            )
        wh_ok = r.status_code == 200 and r.json().get("ok")
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"setWebhook failed: {e}")
    await db.integration_keys.update_one(
        {"setting_id": "integration_keys"},
        {"$set": {"telegram_bot_username": username, "telegram_webhook_secret": secret}},
        upsert=True,
    )
    return {
        "ok": bool(wh_ok),
        "bot_username": username,
        "webhook_url": webhook_url,
        "webhook_set": bool(wh_ok),
        "setWebhook_response": (r.json() if r is not None else None),
    }


@api_router.get("/admin/welcome-emails")
async def admin_get_welcome_emails(current_user: User = Depends(require_admin)):
    """Return current welcome-email templates + on/off toggle (with defaults)."""
    return await _get_welcome_settings()


@api_router.put("/admin/welcome-emails")
async def admin_update_welcome_emails(payload: Dict[str, Any] = Body(default={}), current_user: User = Depends(require_admin)):
    """Update welcome-email templates and/or the on/off toggle."""
    update: Dict[str, Any] = {}
    for k in ("client_subject", "client_body", "provider_subject", "provider_body"):
        if k in payload and payload[k] is not None:
            update[k] = str(payload[k])
    if "enabled" in payload and payload["enabled"] is not None:
        update["enabled"] = bool(payload["enabled"])
    if not update:
        raise HTTPException(status_code=422, detail="No fields to update")
    await db.app_settings.update_one(
        {"setting_id": "welcome_emails"}, {"$set": update}, upsert=True,
    )
    return await _get_welcome_settings()


@api_router.post("/admin/welcome-emails/test")
async def admin_test_welcome_email(payload: Dict[str, Any] = Body(default={}), current_user: User = Depends(require_admin)):
    """Send a preview welcome email of the given role to the admin's own address."""
    role = str(payload.get("role") or "client").lower()
    await _send_welcome_email({"email": current_user.email, "name": current_user.name, "role": role})
    return {"ok": True, "sent_to": current_user.email, "role": role}


@api_router.post("/admin/users/{user_id}/send-welcome")
async def admin_send_welcome_to_user(user_id: str, current_user: User = Depends(require_admin)):
    """Admin: (re)send the role-based welcome email to a specific user now.
    Sends even if automatic welcome emails are toggled off."""
    u = await db.users.find_one({"user_id": user_id}, {"_id": 0, "user_id": 1, "name": 1, "email": 1, "role": 1})
    if not u:
        raise HTTPException(status_code=404, detail="User not found")
    if not (u.get("email") or "").strip():
        raise HTTPException(status_code=400, detail="This user has no email on file.")
    await _send_welcome_email(u, force=True)
    return {"ok": True, "sent_to": u["email"], "role": str(u.get("role") or "client")}


@api_router.get("/admin/search-analytics")
async def admin_search_analytics(days: int = 30, current_user: User = Depends(require_admin)):
    """Aggregated service-search stats for the admin dashboard: totals, top
    services, top regions/cities, per-day trend and recent searches."""
    try:
        days = max(1, min(int(days), 365))
    except Exception:
        days = 30
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    match = {"created_at": {"$gte": since}}

    total = await db.search_events.count_documents(match)

    async def _top(field: str, limit: int = 10):
        cur = db.search_events.aggregate([
            {"$match": {**match, field: {"$nin": [None, ""]}}},
            {"$group": {"_id": f"${field}", "count": {"$sum": 1}}},
            {"$sort": {"count": -1}},
            {"$limit": limit},
        ])
        return [{"label": r["_id"], "count": r["count"]} async for r in cur]

    top_services_named = await _top("category_name", 12)
    top_services_raw = await _top("service_name", 12)
    top_cities = await _top("city", 12)

    by_day_cur = db.search_events.aggregate([
        {"$match": match},
        {"$group": {"_id": {"$substr": ["$created_at", 0, 10]}, "count": {"$sum": 1}}},
        {"$sort": {"_id": 1}},
    ])
    by_day = [{"date": r["_id"], "count": r["count"]} async for r in by_day_cur]

    recent = await db.search_events.find(match, {"_id": 0}).sort("created_at", -1).limit(40).to_list(40)

    return {
        "range_days": days,
        "total_searches": total,
        "top_services": top_services_named,
        "top_services_raw": top_services_raw,
        "top_cities": top_cities,
        "by_day": by_day,
        "recent": recent,
    }


@api_router.post("/admin/telegram/link/{user_id}")
async def admin_telegram_link_for_user(user_id: str, current_user: User = Depends(require_admin)):
    """Admin: generate a one-time Telegram link + code for ANY user so the admin
    can send it to them directly (e.g. paste into chat). The user taps the link,
    presses START, and the webhook stores their chat_id."""
    target = await db.users.find_one({"user_id": user_id}, {"_id": 0, "user_id": 1, "name": 1, "email": 1, "telegram_chat_id": 1})
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    keys = await _get_integration_keys()
    token = (keys.get("telegram_bot_token") or "").strip()
    if not token:
        raise HTTPException(status_code=400, detail="Telegram bot is not configured yet. Add the bot token in the Integrations panel.")
    username = (keys.get("telegram_bot_username") or "").strip()
    if not username:
        me = await _telegram_get_me(token)
        username = (me or {}).get("username") or ""
        if username:
            await db.integration_keys.update_one(
                {"setting_id": "integration_keys"},
                {"$set": {"telegram_bot_username": username}}, upsert=True,
            )
    if not username:
        raise HTTPException(status_code=400, detail="Could not resolve the bot username. Check the bot token.")
    code = secrets.token_urlsafe(6)
    await db.telegram_link_codes.delete_many({"user_id": user_id})
    await db.telegram_link_codes.insert_one({
        "code": code,
        "user_id": user_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    return {
        "code": code,
        "bot_username": username,
        "deep_link": f"https://t.me/{username}?start={code}",
        "already_connected": bool(target.get("telegram_chat_id")),
        "user_name": target.get("name"),
    }


@api_router.get("/admin/telegram/status")
async def admin_telegram_status(current_user: User = Depends(require_admin)):
    keys = await _get_integration_keys()
    token = (keys.get("telegram_bot_token") or "").strip()
    info = None
    if token:
        try:
            async with httpx.AsyncClient(timeout=10.0) as http:
                r = await http.get(f"https://api.telegram.org/bot{token}/getWebhookInfo")
            if r.status_code == 200:
                info = r.json().get("result")
        except Exception:
            pass
    return {
        "token_configured": bool(token),
        "bot_username": keys.get("telegram_bot_username"),
        "admin_chat_ids": await _telegram_admin_chat_ids(),
        "notifications_enabled": keys.get("enable_telegram_notifications") is not False,
        "webhook": info,
    }



@api_router.post("/admin/test-sms")
async def admin_test_sms(payload: Dict[str, Any] = Body(default={}), current_user: User = Depends(require_admin)):
    """Admin diagnostic: send a test SMS and return the full Plivo response so the
    exact delivery failure reason is visible (e.g. unregistered sender number)."""
    to_phone = (payload.get("phone") or "").strip()
    if not to_phone:
        raise HTTPException(status_code=422, detail="Phone number required (E.164, e.g. +14155551234)")
    keys = await _get_integration_keys()
    auth_id, token, src = _plivo_creds(keys)
    if not auth_id or not token or not src:
        return {"ok": False, "error": "Plivo is not configured (Auth ID, Auth Token, sender number all required)",
                "configured": {"auth_id": bool(auth_id), "auth_token": bool(token), "src": bool(src)}}
    if not to_phone.startswith("+"):
        return {"ok": False, "error": "Number must be in E.164 format, e.g. +14155551234"}
    try:
        async with httpx.AsyncClient(timeout=15.0, auth=(auth_id, token)) as http:
            r = await http.post(
                f"https://api.plivo.com/v1/Account/{auth_id}/Message/",
                json={"src": src, "dst": to_phone, "text": "Ono-Fix test message ✅"},
                headers={"Content-Type": "application/json"},
            )
        data = {}
        try:
            data = r.json()
        except Exception:
            pass
        return {
            "ok": r.status_code == 202,
            "status_code": r.status_code,
            "message_uuid": (data.get("message_uuid") or [None])[0] if isinstance(data.get("message_uuid"), list) else data.get("message_uuid"),
            "api_id": data.get("api_id"),
            "plivo_error_message": data.get("error") or data.get("message"),
            "from": src,
            "to": to_phone,
        }
    except Exception as e:
        return {"ok": False, "error": f"Plivo connection error: {e}"}


@api_router.get("/service-area")
async def get_service_area_public():
    """Public: current working zone so the client can pre-check before booking."""
    sa = await _get_service_area()
    return sa


@api_router.get("/admin/service-area")
async def admin_get_service_area(current_user: User = Depends(require_admin)):
    return await _get_service_area()


@api_router.put("/admin/service-area")
async def admin_update_service_area(payload: Dict[str, Any] = Body(...), current_user: User = Depends(require_admin)):
    allowed = {}
    if "enabled" in payload:
        allowed["enabled"] = bool(payload["enabled"])
    if "states" in payload:
        allowed["states"] = [str(s).strip() for s in (payload["states"] or []) if str(s).strip()]
    if "cities" in payload:
        allowed["cities"] = [str(c).strip() for c in (payload["cities"] or []) if str(c).strip()]
    if "centers" in payload:
        centers = []
        for c in (payload["centers"] or []):
            try:
                centers.append({
                    "label": str(c.get("label") or "").strip() or "Zone",
                    "lat": float(c["lat"]),
                    "lng": float(c["lng"]),
                    "radius_miles": float(c.get("radius_miles") or 30),
                })
            except (TypeError, ValueError, KeyError):
                continue
        allowed["centers"] = centers
    if "message" in payload:
        allowed["message"] = str(payload["message"] or "").strip()
    allowed["setting_id"] = "service_area"
    await db.settings.update_one({"setting_id": "service_area"}, {"$set": allowed}, upsert=True)
    return await _get_service_area()


@api_router.post("/waitlist")
async def add_waitlist_entry(payload: Dict[str, Any] = Body(...)):
    """Public: capture people whose location isn't covered yet."""
    entry = {
        "waitlist_id": f"wl_{uuid.uuid4().hex[:12]}",
        "email": str(payload.get("email") or "").strip(),
        "name": str(payload.get("name") or "").strip(),
        "phone": str(payload.get("phone") or "").strip(),
        "state": str(payload.get("state") or "").strip(),
        "city": str(payload.get("city") or "").strip(),
        "zip": str(payload.get("zip") or "").strip(),
        "address": str(payload.get("address") or "").strip(),
        "latitude": payload.get("latitude"),
        "longitude": payload.get("longitude"),
        "category": str(payload.get("category") or "").strip(),
        "category_name": str(payload.get("category_name") or "").strip(),
        "source": str(payload.get("source") or "booking").strip(),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.waitlist.insert_one(entry)
    entry.pop("_id", None)
    return {"ok": True, "waitlist_id": entry["waitlist_id"]}


@api_router.get("/admin/waitlist")
async def admin_get_waitlist(current_user: User = Depends(require_admin)):
    items = await db.waitlist.find({}, {"_id": 0}).sort("created_at", -1).to_list(2000)
    return {"count": len(items), "items": items}


@api_router.get("/admin/waitlist/export")
async def admin_export_waitlist(current_user: User = Depends(require_admin)):
    items = await db.waitlist.find({}, {"_id": 0}).sort("created_at", -1).to_list(5000)
    import csv, io
    buf = io.StringIO()
    cols = ["created_at", "category_name", "email", "name", "phone", "city", "state", "zip", "address", "source"]
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    for it in items:
        w.writerow(it)
    return Response(content=buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename=onofix-waitlist.csv"})



# ==================== END NEW BLOCK ===================

async def calculate_commission(booking_id: str, base_price: float) -> Dict[str, Any]:
    """Calculate commission based on rules hierarchy"""
    booking = await db.bookings.find_one({"booking_id": booking_id}, {"_id": 0})    # Get settings for default commission
    settings = await get_settings()
    default_commission_percent = settings.admin_commission_percentage
    service_fee = settings.fixed_booking_fee

    # Find applicable commission rule (most specific wins)
    query = {"is_active": True}
    rules = await db.commission_rules.find(query, {"_id": 0}).sort("priority", -1).to_list(100)

    commission_percent = default_commission_percent
    commission_type = "percentage"
    applied_rule = None

    for rule in rules:
        # Check if rule applies
        if rule.get("is_global"):
            commission_percent = rule["commission_value"]
            commission_type = rule["commission_type"]
            applied_rule = rule
        elif booking and rule.get("category") == booking.get("category"):
            commission_percent = rule["commission_value"]
            commission_type = rule["commission_type"]
            applied_rule = rule
            break  # More specific rule found
        elif booking and rule.get("city") == booking.get("city"):
            commission_percent = rule["commission_value"]
            commission_type = rule["commission_type"]
            applied_rule = rule

    # Calculate amounts
    if commission_type == "percentage":
        commission_amount = base_price * (commission_percent / 100)
    else:
        commission_amount = commission_percent  # Fixed amount

    total = base_price + commission_amount + service_fee
    tasker_payout = base_price - commission_amount if commission_type == "percentage" else base_price

    return {
        "base_price": round(base_price, 2),
        "commission_percent": commission_percent if commission_type == "percentage" else 0,
        "commission_amount": round(commission_amount, 2),
        "commission_type": commission_type,
        "service_fee": round(service_fee, 2),
        "total_client_pays": round(total, 2),
        "tasker_payout": round(tasker_payout, 2),
        "applied_rule": applied_rule.get("name") if applied_rule else "default"
    }

@api_router.get("/commission/calculate")
async def get_commission_breakdown(
    base_price: float,
    category: Optional[str] = None,
    city: Optional[str] = None
):
    """Calculate commission breakdown for given price"""
    settings = await get_settings()
    default_commission_percent = settings.admin_commission_percentage
    service_fee = settings.fixed_booking_fee

    # Find applicable rule
    query = {"is_active": True}
    if category:
        query["$or"] = [{"is_global": True}, {"category": category}]
    if city:
        query["$or"] = query.get("$or", []) + [{"city": city}]

    rules = await db.commission_rules.find({"is_active": True}, {"_id": 0}).sort("priority", -1).to_list(100)

    commission_percent = default_commission_percent
    commission_type = "percentage"

    for rule in rules:
        if rule.get("is_global"):
            commission_percent = rule["commission_value"]
            commission_type = rule["commission_type"]
        if category and rule.get("category") == category:
            commission_percent = rule["commission_value"]
            commission_type = rule["commission_type"]
            break

    if commission_type == "percentage":
        commission_amount = base_price * (commission_percent / 100)
    else:
        commission_amount = commission_percent

    total = base_price + service_fee  # Client pays base + service fee
    tasker_gets = base_price - commission_amount  # Tasker gets base minus commission

    return {
        "base_price": round(base_price, 2),
        "commission_percent": commission_percent if commission_type == "percentage" else 0,
        "commission_amount": round(commission_amount, 2),
        "service_fee": round(service_fee, 2),
        "total_client_pays": round(total, 2),
        "tasker_payout": round(tasker_gets, 2)
    }

@api_router.get("/admin/commission-rules")
async def get_commission_rules(current_user: User = Depends(require_admin)):
    """Get all commission rules"""
    rules = await db.commission_rules.find({}, {"_id": 0}).sort("priority", -1).to_list(100)
    return rules

@api_router.post("/admin/commission-rules")
async def create_commission_rule(
    data: CommissionRuleCreate,
    current_user: User = Depends(require_admin)
):
    """Create new commission rule"""
    rule_id = f"rule_{uuid.uuid4().hex[:12]}"

    rule = {
        "rule_id": rule_id,
        **data.dict(),
        "is_active": True,
        "created_at": datetime.now(timezone.utc),
        "updated_at": datetime.now(timezone.utc)
    }

    if data.valid_from:
        rule["valid_from"] = datetime.fromisoformat(data.valid_from)
    if data.valid_until:
        rule["valid_until"] = datetime.fromisoformat(data.valid_until)

    await db.commission_rules.insert_one(rule)
    rule.pop("_id", None)

    return rule

@api_router.put("/admin/commission-rules/{rule_id}")
async def update_commission_rule(
    rule_id: str,
    data: CommissionRuleCreate,
    current_user: User = Depends(require_admin)
):
    """Update commission rule"""
    update_dict = data.dict(exclude_unset=True)
    update_dict["updated_at"] = datetime.now(timezone.utc)

    if data.valid_from:
        update_dict["valid_from"] = datetime.fromisoformat(data.valid_from)
    if data.valid_until:
        update_dict["valid_until"] = datetime.fromisoformat(data.valid_until)

    result = await db.commission_rules.update_one(
        {"rule_id": rule_id},
        {"$set": update_dict}
    )

    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Rule not found")

    updated = await db.commission_rules.find_one({"rule_id": rule_id}, {"_id": 0})
    return updated

@api_router.delete("/admin/commission-rules/{rule_id}")
async def delete_commission_rule(
    rule_id: str,
    current_user: User = Depends(require_admin)
):
    """Delete commission rule"""
    result = await db.commission_rules.delete_one({"rule_id": rule_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Rule not found")
    return {"message": "Rule deleted"}

# ==================== TASKER VERIFICATION ENDPOINTS ====================

@api_router.post("/tasker/documents")
async def upload_tasker_document(
    data: TaskerDocumentCreate,
    current_user: User = Depends(get_current_user)
):
    """Tasker uploads verification document"""
    if current_user.role not in [UserRole.PROVIDER, UserRole.ADMIN]:
        raise HTTPException(status_code=403, detail="Only providers can upload documents")

    document_id = f"doc_{uuid.uuid4().hex[:12]}"

    document = {
        "document_id": document_id,
        "user_id": current_user.user_id,
        "document_type": data.document_type,
        "file_data": data.file_data,
        "status": "pending",
        "created_at": datetime.now(timezone.utc),
        "updated_at": datetime.now(timezone.utc)
    }

    if data.expiry_date:
        document["expiry_date"] = datetime.fromisoformat(data.expiry_date)

    await db.tasker_documents.insert_one(document)
    document.pop("_id", None)

    # Update profile verification status
    await db.executor_profiles.update_one(
        {"user_id": current_user.user_id},
        {"$set": {"verification_status": "pending", "updated_at": datetime.now(timezone.utc)}}
    )

    return document

@api_router.get("/tasker/documents")
async def get_my_documents(current_user: User = Depends(get_current_user)):
    """Get current tasker's documents"""
    if current_user.role not in [UserRole.PROVIDER, UserRole.ADMIN]:
        raise HTTPException(status_code=403, detail="Only providers can view documents")

    documents = await db.tasker_documents.find(
        {"user_id": current_user.user_id},
        {"_id": 0}
    ).to_list(50)

    return documents

@api_router.get("/admin/documents/pending")
async def get_pending_documents(current_user: User = Depends(require_admin)):
    """Get all pending documents for review"""
    documents = await db.tasker_documents.find(
        {"status": "pending"},
        {"_id": 0}
    ).to_list(100)

    # Add user info
    for doc in documents:
        user = await db.users.find_one({"user_id": doc["user_id"]}, {"_id": 0, "password_hash": 0, "plain_password": 0})
        doc["user"] = user

    return documents

@api_router.put("/admin/documents/{document_id}/verify")
async def verify_document(
    document_id: str,
    approved: bool,
    rejection_reason: Optional[str] = None,
    current_user: User = Depends(require_admin)
):
    """Admin approves or rejects document"""
    document = await db.tasker_documents.find_one({"document_id": document_id}, {"_id": 0})
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")

    update_data = {
        "status": "approved" if approved else "rejected",
        "verified_by": current_user.user_id,
        "verified_at": datetime.now(timezone.utc),
        "updated_at": datetime.now(timezone.utc)
    }

    if not approved and rejection_reason:
        update_data["rejection_reason"] = rejection_reason

    await db.tasker_documents.update_one(
        {"document_id": document_id},
        {"$set": update_data}
    )

    # Check if all required documents are approved
    user_docs = await db.tasker_documents.find(
        {"user_id": document["user_id"]},
        {"_id": 0}
    ).to_list(50)

    all_approved = all(d["status"] == "approved" for d in user_docs if d["document_type"] in ["id_card", "passport"])

    if all_approved and user_docs:
        await db.executor_profiles.update_one(
            {"user_id": document["user_id"]},
            {"$set": {
                "verification_status": "approved",
                "is_verified": True,
                "updated_at": datetime.now(timezone.utc)
            }}
        )
        # Award verified badge
        badge = {
            "badge_id": f"badge_{uuid.uuid4().hex[:12]}",
            "user_id": document["user_id"],
            "badge_type": "verified",
            "awarded_at": datetime.now(timezone.utc),
            "awarded_by": current_user.user_id,
            "is_active": True
        }
        await db.tasker_badges.insert_one(badge)

    return {"message": "Document verified", "approved": approved}

# ==================== BADGES ENDPOINTS ====================

@api_router.get("/tasker/{user_id}/badges")
async def get_tasker_badges(user_id: str):
    """Get badges for a tasker"""
    badges = await db.tasker_badges.find(
        {"user_id": user_id, "is_active": True},
        {"_id": 0}
    ).to_list(50)
    return badges

@api_router.post("/admin/badges")
async def award_badge(
    data: TaskerBadgeCreate,
    current_user: User = Depends(require_admin)
):
    """Admin awards badge to tasker"""
    badge_id = f"badge_{uuid.uuid4().hex[:12]}"

    badge = {
        "badge_id": badge_id,
        "user_id": data.user_id,
        "badge_type": data.badge_type,
        "awarded_at": datetime.now(timezone.utc),
        "awarded_by": current_user.user_id,
        "is_active": True
    }

    if data.expires_at:
        badge["expires_at"] = datetime.fromisoformat(data.expires_at)

    await db.tasker_badges.insert_one(badge)
    badge.pop("_id", None)

    # Update profile badges
    await db.executor_profiles.update_one(
        {"user_id": data.user_id},
        {"$addToSet": {"badges": data.badge_type}}
    )

    return badge

@api_router.delete("/admin/badges/{badge_id}")
async def revoke_badge(
    badge_id: str,
    current_user: User = Depends(require_admin)
):
    """Admin revokes badge"""
    badge = await db.tasker_badges.find_one({"badge_id": badge_id}, {"_id": 0})
    if not badge:
        raise HTTPException(status_code=404, detail="Badge not found")

    await db.tasker_badges.update_one(
        {"badge_id": badge_id},
        {"$set": {"is_active": False}}
    )

    # Remove from profile
    await db.executor_profiles.update_one(
        {"user_id": badge["user_id"]},
        {"$pull": {"badges": badge["badge_type"]}}
    )

    return {"message": "Badge revoked"}

# ==================== PAYOUT ENDPOINTS ====================

def _luhn_check(card_number: str) -> bool:
    """Validate credit/debit card number via Luhn algorithm."""
    digits = [int(c) for c in card_number if c.isdigit()]
    if len(digits) < 12 or len(digits) > 19:
        return False
    checksum = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        checksum += d
    return checksum % 10 == 0


def _detect_card_brand(card_number: str) -> str:
    n = "".join(c for c in card_number if c.isdigit())
    if n.startswith("4"):
        return "visa"
    if n[:2] in ("34", "37"):
        return "amex"
    if n[:2] in ("51", "52", "53", "54", "55") or (n[:4].isdigit() and 2221 <= int(n[:4]) <= 2720):
        return "mastercard"
    if n.startswith("6011") or n.startswith("65"):
        return "discover"
    return "unknown"


@api_router.post("/tasker/payout-accounts")
async def create_payout_account(
    data: PayoutAccountCreate,
    current_user: User = Depends(get_current_user)
):
    """Tasker adds a payout account (bank or debit card). Only last4 digits are stored —
    full numbers are validated then discarded, awaiting Stripe Connect tokenization."""
    if current_user.role not in [UserRole.PROVIDER, UserRole.ADMIN]:
        raise HTTPException(status_code=403, detail="Only providers can add payout accounts")

    if data.account_type not in ("bank", "card"):
        raise HTTPException(status_code=422, detail="account_type must be 'bank' or 'card'")
    if not data.account_holder_name or len(data.account_holder_name.strip()) < 2:
        raise HTTPException(status_code=422, detail="Account holder name is required")

    account_id = f"acc_{uuid.uuid4().hex[:12]}"
    account = {
        "account_id": account_id,
        "user_id": current_user.user_id,
        "account_type": data.account_type,
        "account_holder_name": data.account_holder_name.strip(),
        "is_default": True,
        "is_verified": False,
        "verification_status": "pending",
        "created_at": datetime.now(timezone.utc),
    }

    if data.account_type == "bank":
        if not data.account_number or not data.routing_number:
            raise HTTPException(status_code=422, detail="Routing and account number are required for a bank")
        acc_num = "".join(c for c in data.account_number if c.isdigit())
        rt_num = "".join(c for c in data.routing_number if c.isdigit())
        if len(acc_num) < 4 or len(acc_num) > 17:
            raise HTTPException(status_code=422, detail="Invalid account number length")
        if len(rt_num) != 9:
            raise HTTPException(status_code=422, detail="Routing number must be 9 digits")
        account["bank_name"] = (data.bank_name or "").strip() or None
        account["account_number_last4"] = acc_num[-4:]
        account["routing_number"] = rt_num  # ABA routing numbers are public, OK to store
    else:  # card
        if not data.card_number or not data.card_exp_month or not data.card_exp_year:
            raise HTTPException(status_code=422, detail="Card number and expiry are required")
        card_num = "".join(c for c in data.card_number if c.isdigit())
        if not _luhn_check(card_num):
            raise HTTPException(status_code=422, detail="Invalid card number")
        if not (1 <= int(data.card_exp_month) <= 12):
            raise HTTPException(status_code=422, detail="Invalid month")
        exp_year = int(data.card_exp_year)
        if exp_year < 100:
            exp_year += 2000
        if exp_year < datetime.now(timezone.utc).year:
            raise HTTPException(status_code=422, detail="The card has expired")
        account["card_brand"] = _detect_card_brand(card_num)
        account["card_last4"] = card_num[-4:]
        account["card_exp_month"] = int(data.card_exp_month)
        account["card_exp_year"] = exp_year

    # Mark older accounts as non-default
    await db.payout_accounts.update_many(
        {"user_id": current_user.user_id},
        {"$set": {"is_default": False}}
    )

    await db.payout_accounts.insert_one(account)
    account.pop("_id", None)

    return account

@api_router.get("/tasker/payout-accounts")
async def get_payout_accounts(current_user: User = Depends(get_current_user)):
    """Get tasker's payout accounts"""
    if current_user.role not in [UserRole.PROVIDER, UserRole.ADMIN]:
        raise HTTPException(status_code=403, detail="Only providers can view payout accounts")

    accounts = await db.payout_accounts.find(
        {"user_id": current_user.user_id},
        {"_id": 0}
    ).to_list(10)

    return accounts

@api_router.get("/tasker/payouts")
async def get_tasker_payouts(current_user: User = Depends(get_current_user)):
    """Get tasker's payout history"""
    if current_user.role not in [UserRole.PROVIDER, UserRole.ADMIN]:
        raise HTTPException(status_code=403, detail="Only providers can view payouts")

    payouts = await db.payouts.find(
        {"user_id": current_user.user_id},
        {"_id": 0}
    ).sort("created_at", -1).to_list(100)

    return payouts


@api_router.delete("/tasker/payout-accounts/{account_id}")
async def delete_payout_account(account_id: str, current_user: User = Depends(get_current_user)):
    """Tasker removes their payout account."""
    if current_user.role not in [UserRole.PROVIDER, UserRole.ADMIN]:
        raise HTTPException(status_code=403, detail="Only providers can modify payout accounts")
    res = await db.payout_accounts.delete_one(
        {"account_id": account_id, "user_id": current_user.user_id}
    )
    if not res.deleted_count:
        raise HTTPException(status_code=404, detail="Payout account not found")
    # Promote some other account to default
    remaining = await db.payout_accounts.find_one({"user_id": current_user.user_id}, {"_id": 0})
    if remaining:
        await db.payout_accounts.update_one(
            {"account_id": remaining["account_id"]},
            {"$set": {"is_default": True}},
        )
    return {"ok": True}


@api_router.post("/tasker/payout-accounts/{account_id}/default")
async def set_default_payout_account(account_id: str, current_user: User = Depends(get_current_user)):
    """Mark this account as the default for the current tasker."""
    if current_user.role not in [UserRole.PROVIDER, UserRole.ADMIN]:
        raise HTTPException(status_code=403, detail="Only providers can modify payout accounts")
    found = await db.payout_accounts.find_one(
        {"account_id": account_id, "user_id": current_user.user_id}, {"_id": 0}
    )
    if not found:
        raise HTTPException(status_code=404, detail="Payout account not found")
    await db.payout_accounts.update_many(
        {"user_id": current_user.user_id}, {"$set": {"is_default": False}}
    )
    await db.payout_accounts.update_one(
        {"account_id": account_id}, {"$set": {"is_default": True}}
    )
    return {"ok": True}


@api_router.post("/admin/payouts/release")
async def release_payout(
    data: PayoutCreate,
    current_user: User = Depends(require_admin)
):
    """Admin releases payout to tasker"""
    # Get default payout account
    account = await db.payout_accounts.find_one(
        {"user_id": data.user_id, "is_default": True},
        {"_id": 0}
    )

    if not account:
        raise HTTPException(status_code=400, detail="Tasker has no payout account")

    # Get settings for commission
    settings = await get_settings()
    commission_percent = settings.admin_commission_percentage
    commission_deducted = data.amount * (commission_percent / 100)
    net_amount = data.amount - commission_deducted

    payout_id = f"payout_{uuid.uuid4().hex[:12]}"

    payout = {
        "payout_id": payout_id,
        "user_id": data.user_id,
        "payout_account_id": account["account_id"],
        "amount": data.amount,
        "currency": "USD",
        "status": "processing",
        "job_ids": data.job_ids,
        "commission_deducted": round(commission_deducted, 2),
        "net_amount": round(net_amount, 2),
        "scheduled_date": datetime.now(timezone.utc),
        "created_at": datetime.now(timezone.utc)
    }

    await db.payouts.insert_one(payout)
    payout.pop("_id", None)

    return payout

@api_router.get("/admin/payouts/pending")
async def get_pending_payouts(current_user: User = Depends(require_admin)):
    """Get all pending payouts"""
    # Get completed tasks that haven't been paid out
    pipeline = [
        {"$match": {"status": {"$in": [TaskStatus.COMPLETED_PENDING_PAYMENT, TaskStatus.PAID]}}},
        {"$group": {
            "_id": "$provider_id",
            "total_amount": {"$sum": "$final_price"},
            "task_count": {"$sum": 1},
            "task_ids": {"$push": "$task_id"}
        }}
    ]

    pending = await db.tasks.aggregate(pipeline).to_list(100)

    # Add user info
    for item in pending:
        user = await db.users.find_one({"user_id": item["_id"]}, {"_id": 0, "password_hash": 0, "plain_password": 0})
        item["user"] = user

    return JSONResponse(content=clean_bson(pending))

# ==================== REFUND ENDPOINTS ====================

@api_router.post("/refunds")
async def request_refund(
    data: RefundCreate,
    current_user: User = Depends(get_current_user)
):
    """Request a refund"""
    booking = await db.bookings.find_one({"booking_id": data.booking_id}, {"_id": 0})
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")

    # Only client or admin can request
    if booking["client_id"] != current_user.user_id and current_user.role != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Access denied")

    refund_id = f"refund_{uuid.uuid4().hex[:12]}"

    refund = {
        "refund_id": refund_id,
        "booking_id": data.booking_id,
        "user_id": current_user.user_id,
        "amount": data.amount,
        "reason": data.reason,
        "status": "requested",
        "created_at": datetime.now(timezone.utc)
    }

    await db.refunds.insert_one(refund)
    refund.pop("_id", None)

    return refund

@api_router.get("/admin/refunds")
async def get_refunds(
    status: Optional[str] = None,
    current_user: User = Depends(require_admin)
):
    """Get all refunds"""
    query = {}
    if status:
        query["status"] = status

    refunds = await db.refunds.find(query, {"_id": 0}).sort("created_at", -1).to_list(100)

    # Add booking and user info
    for refund in refunds:
        booking = await db.bookings.find_one({"booking_id": refund["booking_id"]}, {"_id": 0})
        refund["booking"] = booking
        user = await db.users.find_one({"user_id": refund["user_id"]}, {"_id": 0, "password_hash": 0, "plain_password": 0})
        refund["user"] = user

    return refunds

@api_router.put("/admin/refunds/{refund_id}/approve")
async def approve_refund(
    refund_id: str,
    approved: bool,
    rejection_reason: Optional[str] = None,
    current_user: User = Depends(require_admin)
):
    """Admin approves or rejects refund"""
    refund = await db.refunds.find_one({"refund_id": refund_id}, {"_id": 0})
    if not refund:
        raise HTTPException(status_code=404, detail="Refund not found")

    update_data = {
        "status": "approved" if approved else "rejected",
        "approved_by": current_user.user_id,
        "approved_at": datetime.now(timezone.utc)
    }

    if not approved and rejection_reason:
        update_data["rejection_reason"] = rejection_reason

    await db.refunds.update_one(
        {"refund_id": refund_id},
        {"$set": update_data}
    )

    # Loyalty: reverse points earned for this order when a refund is approved (anti-fraud)
    if approved and refund.get("booking_id"):
        await _reverse_order_points(refund["booking_id"])

    return {"message": "Refund processed", "approved": approved}

# ==================== INVOICE ENDPOINTS ====================

@api_router.get("/invoices/{invoice_id}")
async def get_invoice(
    invoice_id: str,
    current_user: User = Depends(get_current_user)
):
    """Get invoice details"""
    invoice = await db.invoices.find_one({"invoice_id": invoice_id}, {"_id": 0})
    if not invoice:
        raise HTTPException(status_code=404, detail="Invoice not found")

    # Check access
    if current_user.role != UserRole.ADMIN:
        if invoice["client_id"] != current_user.user_id and invoice["tasker_id"] != current_user.user_id:
            raise HTTPException(status_code=403, detail="Access denied")

    # Add related info
    booking = await db.bookings.find_one({"booking_id": invoice["booking_id"]}, {"_id": 0})
    invoice["booking"] = booking

    return invoice

@api_router.get("/client/invoices")
async def get_client_invoices(current_user: User = Depends(get_current_user)):
    """Get client's invoices"""
    invoices = await db.invoices.find(
        {"client_id": current_user.user_id},
        {"_id": 0}
    ).sort("created_at", -1).to_list(100)

    return invoices

@api_router.post("/admin/invoices/generate")
async def generate_invoice(
    booking_id: str,
    current_user: User = Depends(require_admin)
):
    """Generate invoice for completed booking"""
    booking = await db.bookings.find_one({"booking_id": booking_id}, {"_id": 0})
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")

    # Get commission breakdown
    settings = await get_settings()
    base_price = booking.get("total_price", 0)
    commission_percent = settings.admin_commission_percentage
    service_fee = settings.fixed_booking_fee

    commission_amount = base_price * (commission_percent / 100)
    total = base_price + service_fee

    invoice_id = f"inv_{uuid.uuid4().hex[:12]}"
    invoice_number = f"INV-{datetime.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"

    invoice = {
        "invoice_id": invoice_id,
        "booking_id": booking_id,
        "client_id": booking["client_id"],
        "tasker_id": booking.get("provider_id"),
        "base_price": base_price,
        "platform_commission": round(commission_amount, 2),
        "service_fee": service_fee,
        "tax_amount": 0,
        "tip_amount": booking.get("tip_amount", 0),
        "discount_amount": 0,
        "total_amount": round(total, 2),
        "payment_status": booking.get("payment_status", "pending"),
        "invoice_number": invoice_number,
        "invoice_date": datetime.now(timezone.utc),
        "created_at": datetime.now(timezone.utc)
    }

    await db.invoices.insert_one(invoice)
    invoice.pop("_id", None)

    return invoice

# ==================== PROVIDER INVOICE ENDPOINTS ====================

@api_router.get("/provider/invoices")
async def get_provider_invoices(current_user: User = Depends(get_current_user)):
    """Get provider's invoices"""
    if current_user.role not in [UserRole.PROVIDER, UserRole.ADMIN]:
        raise HTTPException(status_code=403, detail="Only providers can view their invoices")

    invoices = await db.invoices.find(
        {"tasker_id": current_user.user_id},
        {"_id": 0}
    ).sort("created_at", -1).to_list(100)

    return invoices

@api_router.post("/provider/invoices/create")
async def provider_create_invoice(
    data: InvoiceCreate,
    current_user: User = Depends(get_current_user)
):
    """Provider creates invoice for completed booking"""
    if current_user.role not in [UserRole.PROVIDER, UserRole.ADMIN]:
        raise HTTPException(status_code=403, detail="Only providers can create invoices")

    # Get booking
    booking = await db.bookings.find_one({"booking_id": data.booking_id}, {"_id": 0})
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")

    # Verify this booking belongs to this provider
    if booking.get("provider_id") != current_user.user_id and current_user.role != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Not authorized to invoice this booking")

    # Check if invoice already exists
    existing = await db.invoices.find_one({"booking_id": data.booking_id})
    if existing:
        raise HTTPException(status_code=400, detail="Invoice already exists for this booking")

    # Get settings for commission
    settings = await get_settings()

    # Calculate price based on hours worked OR booking price
    hourly_rate = booking.get("provider_hourly_rate") or booking.get("total_price", 0) / max(booking.get("estimated_hours", 1), 1)
    if data.hours_worked and data.hours_worked > 0:
        base_price = round(hourly_rate * data.hours_worked, 2)
    else:
        base_price = booking.get("total_price", 0)

    materials = data.materials_cost or 0
    additional = data.additional_charges or 0
    subtotal = base_price + materials + additional

    # Commission is NOT shown to provider - they see their own rate
    commission_percent = settings.admin_commission_percentage
    commission_amount = base_price * (commission_percent / 100)
    service_fee = settings.fixed_booking_fee
    total_for_client = round(subtotal + service_fee, 2)
    provider_earnings = round(base_price - commission_amount + materials + additional, 2)

    invoice_id = f"inv_{uuid.uuid4().hex[:12]}"
    invoice_number = f"INV-{datetime.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"

    # Get client info
    client = await db.users.find_one(
        {"user_id": booking["client_id"]},
        {"_id": 0, "name": 1, "email": 1, "phone": 1, "address": 1}
    )

    # Get provider info
    provider = await db.users.find_one(
        {"user_id": current_user.user_id},
        {"_id": 0, "name": 1, "email": 1, "phone": 1}
    )

    invoice = {
        "invoice_id": invoice_id,
        "booking_id": data.booking_id,
        "client_id": booking["client_id"],
        "tasker_id": current_user.user_id,
        "client_info": client,
        "provider_info": provider,
        # Hours & pricing
        "hours_worked": data.hours_worked,
        "hourly_rate": hourly_rate,
        "base_price": base_price,
        "materials_cost": materials,
        "materials_description": data.materials_description,
        "additional_charges": additional,
        "additional_charges_description": data.additional_charges_description,
        # Totals
        "subtotal": subtotal,
        "platform_commission": round(commission_amount, 2),
        "service_fee": service_fee,
        "tax_amount": 0,
        "tip_amount": booking.get("tip_amount", 0),
        "discount_amount": 0,
        "total_amount": total_for_client,
        "provider_earnings": provider_earnings,
        # Content
        "notes": data.notes,
        "closing_message": data.closing_message,
        "ongoing_job": data.ongoing_job or False,
        # Status
        "payment_status": "pending",
        "invoice_number": invoice_number,
        "invoice_date": datetime.now(timezone.utc),
        "due_date": datetime.now(timezone.utc) + timedelta(days=7),
        "created_at": datetime.now(timezone.utc),
        "line_items": [
            {"description": booking.get("title", "Labor"), "quantity": data.hours_worked or 1, "unit_price": hourly_rate, "total": base_price}
        ]
    }

    if materials > 0:
        invoice["line_items"].append({
            "description": data.materials_description or "Materials & Supplies",
            "quantity": 1, "unit_price": materials, "total": materials
        })
    if additional > 0:
        invoice["line_items"].append({
            "description": data.additional_charges_description or "Additional charges",
            "quantity": 1, "unit_price": additional, "total": additional
        })

    await db.invoices.insert_one(invoice)
    invoice.pop("_id", None)

    # Save provider's review of client (if provided)
    if data.client_review_rating:
        review_id = f"rev_{uuid.uuid4().hex[:12]}"
        client_review = {
            "review_id": review_id,
            "reviewer_id": current_user.user_id,
            "reviewer_name": provider.get("name", "Tasker"),
            "reviewer_role": "provider",
            "reviewee_id": booking["client_id"],
            "reviewee_role": "client",
            "booking_id": data.booking_id,
            "rating": data.client_review_rating,
            "comment": data.client_review_comment or "",
            "created_at": datetime.now(timezone.utc)
        }
        await db.reviews.insert_one(client_review)

    # Update booking status to completed_pending_payment
    await db.bookings.update_one(
        {"booking_id": data.booking_id},
        {"$set": {"status": "completed_pending_payment", "invoice_id": invoice_id, "completed_at": datetime.now(timezone.utc)}}
    )

    # Notify client
    await create_notification(
        user_id=booking["client_id"],
        notification_type="payment_received",
        title="New invoice",
        message=f"Pro {provider.get('name', 'Pro')} created invoice #{invoice_number} for ${total_for_client:.2f}",
        related_id=invoice_id,
        related_type="invoice"
    )

    return invoice

@api_router.post("/provider/invoices/{invoice_id}/send")
async def send_invoice(
    invoice_id: str,
    current_user: User = Depends(get_current_user)
):
    """Send invoice to client (mark as sent)"""
    if current_user.role not in [UserRole.PROVIDER, UserRole.ADMIN]:
        raise HTTPException(status_code=403, detail="Only providers can send invoices")

    invoice = await db.invoices.find_one({"invoice_id": invoice_id}, {"_id": 0})
    if not invoice:
        raise HTTPException(status_code=404, detail="Invoice not found")

    if invoice["tasker_id"] != current_user.user_id and current_user.role != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Not authorized")

    await db.invoices.update_one(
        {"invoice_id": invoice_id},
        {"$set": {"sent_at": datetime.now(timezone.utc), "status": "sent"}}
    )

    return {"message": "Invoice sent successfully", "invoice_id": invoice_id}


# ─── CLIENT: Confirm invoice + pay + review ───────────────────────────────────

class InvoiceConfirm(BaseModel):
    payment_method: str = "card"   # card | stripe | zelle | venmo | cash
    tip_amount: Optional[float] = 0.0
    provider_review_rating: Optional[float] = None
    provider_review_comment: Optional[str] = None
    add_to_favorites: Optional[bool] = False
    task_comment: Optional[str] = None

@api_router.post("/client/invoices/{invoice_id}/confirm")
async def client_confirm_invoice(
    invoice_id: str,
    data: InvoiceConfirm,
    current_user: User = Depends(get_current_user)
):
    """Client confirms and pays invoice"""
    invoice = await db.invoices.find_one({"invoice_id": invoice_id}, {"_id": 0})
    if not invoice:
        raise HTTPException(status_code=404, detail="Invoice not found")
    if invoice["client_id"] != current_user.user_id:
        raise HTTPException(status_code=403, detail="Access denied")
    if invoice.get("payment_status") == "paid":
        raise HTTPException(status_code=400, detail="Invoice already paid")

    tip = data.tip_amount or 0
    total_paid = round(invoice["total_amount"] + tip, 2)

    await db.invoices.update_one(
        {"invoice_id": invoice_id},
        {"$set": {
            "payment_status": "paid",
            "payment_method": data.payment_method,
            "tip_amount": tip,
            "total_paid": total_paid,
            "task_comment": data.task_comment,
            "paid_at": datetime.now(timezone.utc)
        }}
    )

    # Update booking status
    await db.bookings.update_one(
        {"booking_id": invoice["booking_id"]},
        {"$set": {"status": "paid", "payment_status": "paid"}}
    )

    # Save review of provider
    if data.provider_review_rating:
        review_id = f"rev_{uuid.uuid4().hex[:12]}"
        client = await db.users.find_one({"user_id": current_user.user_id}, {"_id": 0, "name": 1})
        await db.reviews.insert_one({
            "review_id": review_id,
            "reviewer_id": current_user.user_id,
            "reviewer_name": client.get("name", "Client"),
            "reviewer_role": "client",
            "provider_id": invoice["tasker_id"],
            "booking_id": invoice["booking_id"],
            "rating": data.provider_review_rating,
            "comment": data.provider_review_comment or "",
            "created_at": datetime.now(timezone.utc)
        })

    # Add to favorites
    if data.add_to_favorites:
        await db.users.update_one(
            {"user_id": current_user.user_id},
            {"$addToSet": {"favorite_providers": invoice["tasker_id"]}}
        )

    # Notify provider
    await create_notification(
        user_id=invoice["tasker_id"],
        notification_type="payment_received",
        title="Payment Received",
        message=f"Invoice #{invoice['invoice_number']} paid! ${total_paid:.2f}",
        related_id=invoice_id,
        related_type="invoice"
    )

    return {"message": "Invoice paid successfully", "total_paid": total_paid}


@api_router.get("/client/payment-stats")
async def client_payment_stats(current_user: User = Depends(get_current_user)):
    """Client payment statistics"""
    invoices = await db.invoices.find(
        {"client_id": current_user.user_id}, {"_id": 0}
    ).to_list(1000)

    total_paid = sum(i.get("total_amount", 0) for i in invoices if i.get("payment_status") == "paid")
    total_pending = sum(i.get("total_amount", 0) for i in invoices if i.get("payment_status") == "pending")
    paid_count = len([i for i in invoices if i.get("payment_status") == "paid"])
    pending_count = len([i for i in invoices if i.get("payment_status") == "pending"])

    return {
        "total_invoices": len(invoices),
        "paid_count": paid_count,
        "pending_count": pending_count,
        "total_paid": round(total_paid, 2),
        "total_pending": round(total_pending, 2),
        "invoices": invoices
    }


# ─── TASKER: Reschedule + Cancel with reason ─────────────────────────────────

class TaskReschedule(BaseModel):
    new_date: str
    new_time: str
    reason: Optional[str] = None

class TaskCancelByProvider(BaseModel):
    reason: str
    details: Optional[str] = None

@api_router.post("/tasks/{task_id}/reschedule")
async def reschedule_task(
    task_id: str,
    data: TaskReschedule,
    current_user: User = Depends(get_current_user)
):
    """Provider proposes a new time for a task"""
    task = await db.tasks.find_one({"task_id": task_id}, {"_id": 0})
    if not task and True:
        # Try bookings
        task = await db.bookings.find_one({"booking_id": task_id}, {"_id": 0})
        collection = "bookings"
        id_field = "booking_id"
    else:
        collection = "tasks"
        id_field = "task_id"

    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    provider_id = task.get("provider_id") or task.get("tasker_id")
    if provider_id != current_user.user_id and current_user.role != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Not authorized")

    await getattr(db, collection).update_one(
        {id_field: task_id},
        {"$set": {
            "reschedule_requested": True,
            "proposed_date": data.new_date,
            "proposed_time": data.new_time,
            "reschedule_reason": data.reason,
            "updated_at": datetime.now(timezone.utc)
        }}
    )

    # Notify client
    client_id = task.get("client_id") or task.get("user_id")
    if client_id:
        provider = await db.users.find_one({"user_id": current_user.user_id}, {"_id": 0, "name": 1})
        await create_notification(
            user_id=client_id,
            notification_type="task_updated",
            title="Reschedule Requested",
            message=f"{provider.get('name','Tasker')} wants to reschedule to {data.new_date} at {data.new_time}",
            related_id=task_id,
            related_type=collection[:-1]
        )

    return {"message": "Reschedule proposed", "proposed_date": data.new_date, "proposed_time": data.new_time}


@api_router.post("/tasks/{task_id}/cancel-by-provider")
async def cancel_task_by_provider(
    task_id: str,
    data: TaskCancelByProvider,
    current_user: User = Depends(get_current_user)
):
    """Provider cancels a task with a reason"""
    if current_user.role not in [UserRole.PROVIDER, UserRole.ADMIN]:
        raise HTTPException(status_code=403, detail="Only providers can cancel tasks")

    # Try tasks first, then bookings
    task = await db.tasks.find_one({"task_id": task_id}, {"_id": 0})
    if task:
        collection, id_field = "tasks", "task_id"
    else:
        task = await db.bookings.find_one({"booking_id": task_id}, {"_id": 0})
        collection, id_field = "bookings", "booking_id"

    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    provider_id = task.get("provider_id") or task.get("tasker_id")
    if provider_id != current_user.user_id and current_user.role != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Not authorized")

    await getattr(db, collection).update_one(
        {id_field: task_id},
        {"$set": {
            "status": "cancelled_by_tasker",
            "cancellation_reason": data.reason,
            "cancellation_details": data.details,
            "cancelled_at": datetime.now(timezone.utc),
            "cancelled_by": current_user.user_id
        }}
    )

    client_id = task.get("client_id") or task.get("user_id")
    if client_id:
        provider = await db.users.find_one({"user_id": current_user.user_id}, {"_id": 0, "name": 1})
        await create_notification(
            user_id=client_id,
            notification_type="task_cancelled",
            title="Task Cancelled",
            message=f"{provider.get('name','Tasker')} cancelled the task. Reason: {data.reason}",
            related_id=task_id,
            related_type=collection[:-1]
        )

    return {"message": "Task cancelled", "reason": data.reason}


# ─── ADMIN: Force charge + extended block + give promo ───────────────────────

class AdminBlockUser(BaseModel):
    reason: str
    duration_hours: Optional[int] = None   # None = permanent
    details: Optional[str] = None

class AdminGivePromo(BaseModel):
    user_id: str
    discount_type: str = "percent"   # percent | fixed
    discount_value: float
    expires_days: int = 30
    note: Optional[str] = None

@api_router.post("/admin/invoices/{invoice_id}/force-charge")
async def admin_force_charge(
    invoice_id: str,
    current_user: User = Depends(require_admin)
):
    """Admin forces payment charge when client hasn't confirmed"""
    invoice = await db.invoices.find_one({"invoice_id": invoice_id}, {"_id": 0})
    if not invoice:
        raise HTTPException(status_code=404, detail="Invoice not found")
    if invoice.get("payment_status") == "paid":
        raise HTTPException(status_code=400, detail="Already paid")

    # Check if client has a saved payment method
    client = await db.users.find_one({"user_id": invoice["client_id"]}, {"_id": 0})
    payment_methods = client.get("payment_methods") or []
    has_card = any(pm.get("type") in ["card", "stripe"] for pm in payment_methods)

    if not has_card:
        # Mark as pending_admin_charge — needs manual processing
        await db.invoices.update_one(
            {"invoice_id": invoice_id},
            {"$set": {
                "payment_status": "pending_admin_charge",
                "admin_charge_attempted_at": datetime.now(timezone.utc),
                "admin_charge_note": "No card on file — manual follow-up required"
            }}
        )
        return {"message": "No payment method on file — marked for follow-up", "status": "pending_admin_charge"}

    # Simulate charge (real Stripe charge would go here)
    await db.invoices.update_one(
        {"invoice_id": invoice_id},
        {"$set": {
            "payment_status": "paid",
            "payment_method": "admin_forced",
            "paid_at": datetime.now(timezone.utc),
            "charged_by_admin": current_user.user_id
        }}
    )
    await db.bookings.update_one(
        {"booking_id": invoice["booking_id"]},
        {"$set": {"status": "paid", "payment_status": "paid"}}
    )

    # Notify client
    await create_notification(
        user_id=invoice["client_id"],
        notification_type="payment_received",
        title="Payment Processed",
        message=f"Admin charged your card for invoice #{invoice.get('invoice_number')} — ${invoice['total_amount']:.2f}",
        related_id=invoice_id,
        related_type="invoice"
    )

    return {"message": "Payment charged successfully", "total_amount": invoice["total_amount"]}


@api_router.post("/admin/users/{user_id}/block-extended")
async def block_user_extended(
    user_id: str,
    data: AdminBlockUser,
    current_user: User = Depends(require_admin)
):
    """Admin blocks user — permanently or for a duration"""
    user = await db.users.find_one({"user_id": user_id}, {"_id": 0})
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    blocked_until = None
    if data.duration_hours:
        blocked_until = datetime.now(timezone.utc) + timedelta(hours=data.duration_hours)

    await db.users.update_one(
        {"user_id": user_id},
        {"$set": {
            "is_blocked": True,
            "blocked_reason": data.reason,
            "blocked_details": data.details,
            "blocked_by": current_user.user_id,
            "blocked_at": datetime.now(timezone.utc),
            "blocked_until": blocked_until
        }}
    )

    duration_str = f"for {data.duration_hours}h" if data.duration_hours else "permanently"
    await create_notification(
        user_id=user_id,
        notification_type="account_blocked",
        title="Account Blocked",
        message=f"Your account has been blocked {duration_str}. Reason: {data.reason}",
        related_id=user_id,
        related_type="user"
    )

    return {
        "message": f"User blocked {duration_str}",
        "user_id": user_id,
        "blocked_until": blocked_until.isoformat() if blocked_until else "permanent"
    }


@api_router.post("/admin/users/{user_id}/give-promo")
async def admin_give_promo(
    user_id: str,
    data: AdminGivePromo,
    current_user: User = Depends(require_admin)
):
    """Admin gives a personal promo code to a user"""
    user = await db.users.find_one({"user_id": user_id}, {"_id": 0, "name": 1, "email": 1})
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    code = f"GIFT{uuid.uuid4().hex[:8].upper()}"
    code_id = f"promo_{uuid.uuid4().hex[:12]}"
    expires_at = datetime.now(timezone.utc) + timedelta(days=data.expires_days)

    promo = {
        "code_id": code_id,
        "code": code,
        "discount_type": data.discount_type,
        "discount_value": data.discount_value,
        "max_uses": 1,
        "current_uses": 0,
        "is_active": True,
        "assigned_user_id": user_id,
        "expires_at": expires_at,
        "note": data.note,
        "created_by": current_user.user_id,
        "created_at": datetime.now(timezone.utc)
    }
    await db.promo_codes.insert_one(promo)

    discount_str = f"{data.discount_value}%" if data.discount_type == "percent" else f"${data.discount_value}"
    await create_notification(
        user_id=user_id,
        notification_type="promo_received",
        title="🎁 You got a promo!",
        message=f"Admin gave you a {discount_str} discount code: {code}. Valid for {data.expires_days} days.",
        related_id=code_id,
        related_type="promo"
    )

    return {"message": "Promo sent", "code": code, "discount": discount_str, "expires_at": expires_at.isoformat()}


@api_router.get("/admin/invoices/pending")
async def get_pending_invoices(current_user: User = Depends(require_admin)):
    """Get all invoices pending client confirmation"""
    invoices = await db.invoices.find(
        {"payment_status": {"$in": ["pending", "pending_admin_charge"]}},
        {"_id": 0}
    ).sort("created_at", -1).to_list(200)
    return invoices


# ==================== PHOTO STORAGE SYSTEM ====================
# Photos saved as: {storage_path}/{task_id}/{YYYY-MM-DD}/{uuid}.jpg
# MongoDB collection: task_photos — stores metadata + base64 for quick access
# Disk: actual files for archiving/download

import base64 as b64mod
import zipfile as zipmod
import io

def _photo_disk_path(storage_path: str, task_id: str, photo_id: str, created_at: datetime) -> Path:
    date_str = created_at.strftime("%Y-%m-%d")
    folder = Path(storage_path) / task_id / date_str
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{photo_id}.jpg"

async def _save_photo_to_disk(storage_path: str, task_id: str, photo_id: str,
                               created_at: datetime, base64_data: str) -> str:
    """Save base64 photo to disk, return relative path."""
    try:
        # Strip data URI prefix if present
        if "," in base64_data:
            base64_data = base64_data.split(",", 1)[1]
        raw = b64mod.b64decode(base64_data)
        path = _photo_disk_path(storage_path, task_id, photo_id, created_at)
        path.write_bytes(raw)
        return str(path)
    except Exception as e:
        logging.warning(f"Could not save photo to disk: {e}")
        return ""


class PhotoUpload(BaseModel):
    task_id: str
    photos: List[str]          # list of base64 strings
    uploader_role: str = "provider"   # provider | client
    description: Optional[str] = None

class PhotoCleanupRequest(BaseModel):
    older_than_days: Optional[int] = None   # override settings value
    action: Optional[str] = None            # override: delete | archive
    dry_run: bool = False                   # just count, don't act


@api_router.post("/tasks/{task_id}/photos")
async def upload_task_photos(
    task_id: str,
    data: PhotoUpload,
    current_user: User = Depends(get_current_user)
):
    """Upload work-proof photos for a task (provider or client)."""
    settings = await get_settings()
    storage_path = settings.photo_storage_path
    max_mb = settings.photo_max_size_mb or 5.0

    # Verify task exists (bookings or tasks)
    task = await db.bookings.find_one({"booking_id": task_id}, {"_id": 0}) \
        or await db.tasks.find_one({"task_id": task_id}, {"_id": 0})
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    saved = []
    now = datetime.now(timezone.utc)

    for b64 in data.photos:
        # Size check
        raw_size = len(b64) * 3 / 4 / (1024 * 1024)
        if raw_size > max_mb:
            continue  # skip oversized

        photo_id = f"ph_{uuid.uuid4().hex[:16]}"
        disk_path = await _save_photo_to_disk(storage_path, task_id, photo_id, now, b64)

        doc = {
            "photo_id": photo_id,
            "task_id": task_id,
            "uploader_id": current_user.user_id,
            "uploader_role": data.uploader_role,
            "uploader_name": current_user.name if hasattr(current_user, 'name') else "",
            "description": data.description,
            "base64_data": b64,          # stored for quick preview
            "disk_path": disk_path,
            "size_kb": round(raw_size * 1024, 1),
            "created_at": now,
            "date_folder": now.strftime("%Y-%m-%d"),
        }
        await db.task_photos.insert_one(doc)
        doc.pop("_id", None)
        doc.pop("base64_data", None)   # don't return raw data in list
        saved.append({"photo_id": photo_id, "disk_path": disk_path, "size_kb": doc["size_kb"]})

    # Also attach photo_ids to the task/booking record
    await db.bookings.update_one(
        {"booking_id": task_id},
        {"$push": {"completion_photo_ids": {"$each": [s["photo_id"] for s in saved]}}}
    )

    return {"uploaded": len(saved), "photos": saved, "task_id": task_id}


@api_router.get("/tasks/{task_id}/photos")
async def get_task_photos(
    task_id: str,
    include_data: bool = False,
    current_user: User = Depends(get_current_user)
):
    """Get all photos for a task. include_data=true returns base64."""
    projection = {"_id": 0}
    if not include_data:
        projection["base64_data"] = 0

    photos = await db.task_photos.find(
        {"task_id": task_id}, projection
    ).sort("created_at", 1).to_list(200)
    return {"task_id": task_id, "count": len(photos), "photos": photos}


@api_router.delete("/tasks/{task_id}/photos/{photo_id}")
async def delete_task_photo(
    task_id: str,
    photo_id: str,
    current_user: User = Depends(require_admin)
):
    """Admin deletes a specific photo."""
    photo = await db.task_photos.find_one({"photo_id": photo_id, "task_id": task_id}, {"_id": 0})
    if not photo:
        raise HTTPException(status_code=404, detail="Photo not found")

    # Remove from disk
    if photo.get("disk_path"):
        try:
            Path(photo["disk_path"]).unlink(missing_ok=True)
        except Exception:
            pass

    await db.task_photos.delete_one({"photo_id": photo_id})
    return {"message": "Photo deleted", "photo_id": photo_id}


# ─── Admin: Browse all photos ─────────────────────────────────────────────────

@api_router.get("/admin/photos")
async def admin_list_photos(
    task_id: Optional[str] = None,
    uploader_role: Optional[str] = None,
    date_from: Optional[str] = None,   # YYYY-MM-DD
    date_to: Optional[str] = None,
    page: int = 1,
    page_size: int = 50,
    current_user: User = Depends(require_admin)
):
    """Admin: paginated list of all task photos with filters."""
    query: dict = {}
    if task_id:
        query["task_id"] = task_id
    if uploader_role:
        query["uploader_role"] = uploader_role
    if date_from or date_to:
        dt_filter = {}
        if date_from:
            dt_filter["$gte"] = datetime.fromisoformat(date_from).replace(tzinfo=timezone.utc)
        if date_to:
            dt_filter["$lte"] = datetime.fromisoformat(date_to).replace(tzinfo=timezone.utc)
        query["created_at"] = dt_filter

    total = await db.task_photos.count_documents(query)
    skip = (page - 1) * page_size
    photos = await db.task_photos.find(
        query, {"_id": 0, "base64_data": 0}
    ).sort("created_at", -1).skip(skip).limit(page_size).to_list(page_size)

    # Group by task_id for UI convenience
    grouped: dict = {}
    for p in photos:
        tid = p["task_id"]
        grouped.setdefault(tid, []).append(p)

    # Total storage estimate
    total_kb = await db.task_photos.aggregate([
        {"$match": query},
        {"$group": {"_id": None, "total_kb": {"$sum": "$size_kb"}}}
    ]).to_list(1)
    total_mb = round((total_kb[0]["total_kb"] if total_kb else 0) / 1024, 2)

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": max(1, (total + page_size - 1) // page_size),
        "total_mb": total_mb,
        "grouped_by_task": grouped,
        "photos": photos
    }


@api_router.get("/admin/photos/{photo_id}/data")
async def admin_get_photo_data(
    photo_id: str,
    current_user: User = Depends(require_admin)
):
    """Admin: get full base64 data for a photo."""
    photo = await db.task_photos.find_one({"photo_id": photo_id}, {"_id": 0})
    if not photo:
        raise HTTPException(status_code=404, detail="Photo not found")
    return photo


@api_router.get("/admin/photos/download/archive")
async def admin_download_photo_archive(
    task_id: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    current_user: User = Depends(require_admin)
):
    """Admin: download ZIP archive of photos matching filter."""
    from fastapi.responses import StreamingResponse

    query: dict = {}
    if task_id:
        query["task_id"] = task_id
    if date_from or date_to:
        dt_filter = {}
        if date_from:
            dt_filter["$gte"] = datetime.fromisoformat(date_from).replace(tzinfo=timezone.utc)
        if date_to:
            dt_filter["$lte"] = datetime.fromisoformat(date_to).replace(tzinfo=timezone.utc)
        query["created_at"] = dt_filter

    photos = await db.task_photos.find(query, {"_id": 0}).to_list(1000)
    if not photos:
        raise HTTPException(status_code=404, detail="No photos found for this filter")

    buf = io.BytesIO()
    with zipmod.ZipFile(buf, "w", zipmod.ZIP_DEFLATED) as zf:
        for p in photos:
            b64_data = p.get("base64_data", "")
            if not b64_data:
                # Try reading from disk
                disk = p.get("disk_path", "")
                if disk and Path(disk).exists():
                    raw = Path(disk).read_bytes()
                else:
                    continue
            else:
                if "," in b64_data:
                    b64_data = b64_data.split(",", 1)[1]
                try:
                    raw = b64mod.b64decode(b64_data)
                except Exception:
                    continue
            date_str = p.get("date_folder", "unknown")
            fname = f"{p['task_id']}/{date_str}/{p['photo_id']}.jpg"
            zf.writestr(fname, raw)

    buf.seek(0)
    filename = f"photos_{task_id or 'all'}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.zip"
    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


@api_router.delete("/admin/photos/bulk")
async def admin_bulk_delete_photos(
    task_id: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    current_user: User = Depends(require_admin)
):
    """Admin: bulk delete photos by filter."""
    query: dict = {}
    if task_id:
        query["task_id"] = task_id
    if date_from or date_to:
        dt_filter = {}
        if date_from:
            dt_filter["$gte"] = datetime.fromisoformat(date_from).replace(tzinfo=timezone.utc)
        if date_to:
            dt_filter["$lte"] = datetime.fromisoformat(date_to).replace(tzinfo=timezone.utc)
        query["created_at"] = dt_filter

    photos = await db.task_photos.find(query, {"_id": 0, "disk_path": 1, "photo_id": 1}).to_list(10000)
    deleted_disk = 0
    for p in photos:
        if p.get("disk_path"):
            try:
                Path(p["disk_path"]).unlink(missing_ok=True)
                deleted_disk += 1
            except Exception:
                pass

    result = await db.task_photos.delete_many(query)
    return {
        "deleted_db": result.deleted_count,
        "deleted_disk": deleted_disk,
        "message": f"Deleted {result.deleted_count} photos from DB, {deleted_disk} from disk"
    }


# ─── Auto-cleanup: run on startup + can be triggered manually ─────────────────

async def run_photo_cleanup(dry_run: bool = False) -> dict:
    """Core cleanup logic: archive or delete photos older than retention period."""
    settings = await get_settings()

    if not settings.photo_auto_cleanup_enabled and not dry_run:
        return {"skipped": True, "reason": "Auto cleanup disabled"}

    retention_days = settings.photo_retention_days or 180
    cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
    action = settings.photo_cleanup_action or "delete"
    archive_path = settings.photo_archive_path or "./task_photos_archive"

    query = {"created_at": {"$lt": cutoff}}
    photos = await db.task_photos.find(query, {"_id": 0}).to_list(100000)

    result = {
        "dry_run": dry_run,
        "retention_days": retention_days,
        "cutoff_date": cutoff.isoformat(),
        "action": action,
        "photos_found": len(photos),
        "processed": 0,
        "errors": 0
    }

    if dry_run:
        total_kb = sum(p.get("size_kb", 0) for p in photos)
        result["total_mb_to_clean"] = round(total_kb / 1024, 2)
        return result

    if action == "archive":
        # Group into one ZIP per task+date
        groups: dict = {}
        for p in photos:
            key = f"{p['task_id']}_{p.get('date_folder','unknown')}"
            groups.setdefault(key, []).append(p)

        arch_root = Path(archive_path)
        arch_root.mkdir(parents=True, exist_ok=True)

        for key, group_photos in groups.items():
            zip_path = arch_root / f"{key}_{datetime.now().strftime('%Y%m%d')}.zip"
            try:
                with zipmod.ZipFile(zip_path, "w", zipmod.ZIP_DEFLATED) as zf:
                    for p in group_photos:
                        b64_data = p.get("base64_data", "")
                        if not b64_data and p.get("disk_path") and Path(p["disk_path"]).exists():
                            raw = Path(p["disk_path"]).read_bytes()
                        elif b64_data:
                            if "," in b64_data:
                                b64_data = b64_data.split(",", 1)[1]
                            try:
                                raw = b64mod.b64decode(b64_data)
                            except Exception:
                                result["errors"] += 1
                                continue
                        else:
                            result["errors"] += 1
                            continue
                        zf.writestr(f"{p['photo_id']}.jpg", raw)
                result["processed"] += len(group_photos)
            except Exception as e:
                logging.error(f"Archive error for {key}: {e}")
                result["errors"] += len(group_photos)

    # Delete from disk and DB regardless of archive action
    for p in photos:
        if p.get("disk_path"):
            try:
                Path(p["disk_path"]).unlink(missing_ok=True)
            except Exception:
                pass

    del_result = await db.task_photos.delete_many(query)
    result["deleted_from_db"] = del_result.deleted_count
    if action == "delete":
        result["processed"] = del_result.deleted_count

    # Update last run timestamp
    await db.settings.update_one(
        {"setting_id": "app_settings"},
        {"$set": {"photo_cleanup_last_run": datetime.now(timezone.utc)}},
        upsert=True
    )

    logging.info(f"Photo cleanup done: {result}")
    return result


@api_router.post("/admin/photos/cleanup")
async def admin_trigger_cleanup(
    data: PhotoCleanupRequest,
    current_user: User = Depends(require_admin)
):
    """Admin manually triggers photo cleanup."""
    # Allow per-request overrides
    settings = await get_settings()
    if data.older_than_days:
        settings.photo_retention_days = data.older_than_days
    if data.action:
        settings.photo_cleanup_action = data.action
    # Temporarily force enable for this run
    settings.photo_auto_cleanup_enabled = True

    result = await run_photo_cleanup(dry_run=data.dry_run)
    return result


@api_router.get("/admin/photos/storage-stats")
async def admin_photo_storage_stats(current_user: User = Depends(require_admin)):
    """Admin: storage usage statistics."""
    settings = await get_settings()

    pipeline = [
        {"$group": {
            "_id": None,
            "total_photos": {"$sum": 1},
            "total_kb": {"$sum": "$size_kb"},
            "by_role": {"$push": "$uploader_role"},
        }},
    ]
    agg = await db.task_photos.aggregate(pipeline).to_list(1)
    stats = agg[0] if agg else {"total_photos": 0, "total_kb": 0}

    # Count by role
    role_counts = {}
    for r in stats.get("by_role", []):
        role_counts[r] = role_counts.get(r, 0) + 1

    # Count old photos
    retention_days = settings.photo_retention_days or 180
    cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
    old_count = await db.task_photos.count_documents({"created_at": {"$lt": cutoff}})
    old_kb_agg = await db.task_photos.aggregate([
        {"$match": {"created_at": {"$lt": cutoff}}},
        {"$group": {"_id": None, "kb": {"$sum": "$size_kb"}}}
    ]).to_list(1)
    old_mb = round((old_kb_agg[0]["kb"] if old_kb_agg else 0) / 1024, 2)

    # Photos per task (top 10)
    by_task = await db.task_photos.aggregate([
        {"$group": {"_id": "$task_id", "count": {"$sum": 1}, "kb": {"$sum": "$size_kb"}}},
        {"$sort": {"count": -1}},
        {"$limit": 10}
    ]).to_list(10)

    return JSONResponse(content=clean_bson({
        "total_photos": stats.get("total_photos", 0),
        "total_mb": round(stats.get("total_kb", 0) / 1024, 2),
        "by_uploader_role": role_counts,
        "old_photos_count": old_count,
        "old_photos_mb": old_mb,
        "retention_days": retention_days,
        "auto_cleanup_enabled": settings.photo_auto_cleanup_enabled,
        "cleanup_action": settings.photo_cleanup_action,
        "last_cleanup": settings.photo_cleanup_last_run,
        "top_tasks_by_photos": by_task,
        "storage_path": settings.photo_storage_path,
    }))


# ─── Background auto-cleanup task (runs hourly, acts on schedule) ─────────────

async def _auto_cleanup_loop():
    """Background loop: checks daily if cleanup should run."""
    await asyncio.sleep(30)   # wait for app startup
    while True:
        try:
            settings = await get_settings()
            if settings.photo_auto_cleanup_enabled:
                last = settings.photo_cleanup_last_run
                # Run once per day
                if last is None or (datetime.now(timezone.utc) - last).total_seconds() > 86400:
                    logging.info("Running scheduled photo cleanup...")
                    result = await run_photo_cleanup(dry_run=False)
                    logging.info(f"Scheduled cleanup result: {result}")
        except Exception as e:
            logging.error(f"Auto cleanup error: {e}")
        await asyncio.sleep(3600)   # check every hour


# ==================== SERVICE ZONES / GEOFENCING ====================

@api_router.get("/admin/service-zones")
async def get_service_zones(current_user: User = Depends(require_admin)):
    """Get all service zones"""
    zones = await db.service_zones.find({}, {"_id": 0}).to_list(100)
    return zones

@api_router.get("/service-zones/active")
async def get_active_service_zones():
    """Get active service zones (public)"""
    zones = await db.service_zones.find(
        {"is_active": True},
        {"_id": 0}
    ).to_list(100)
    return zones

@api_router.post("/admin/service-zones")
async def create_service_zone(
    data: ServiceZoneCreate,
    current_user: User = Depends(require_admin)
):
    """Create new service zone"""
    zone_id = f"zone_{uuid.uuid4().hex[:12]}"

    zone = {
        "zone_id": zone_id,
        "name": data.name,
        "description": data.description,
        "coordinates": data.coordinates,
        "center_lat": data.center_lat,
        "center_lng": data.center_lng,
        "is_active": True,
        "service_fee_multiplier": data.service_fee_multiplier,
        "min_order_amount": data.min_order_amount,
        "max_distance_km": data.max_distance_km,
        "active_taskers": 0,
        "color": data.color,
        "created_at": datetime.now(timezone.utc),
        "updated_at": datetime.now(timezone.utc)
    }

    await db.service_zones.insert_one(zone)
    zone.pop("_id", None)

    return zone

@api_router.put("/admin/service-zones/{zone_id}")
async def update_service_zone(
    zone_id: str,
    data: ServiceZoneUpdate,
    current_user: User = Depends(require_admin)
):
    """Update service zone"""
    zone = await db.service_zones.find_one({"zone_id": zone_id})
    if not zone:
        raise HTTPException(status_code=404, detail="Service zone not found")

    update_data = {k: v for k, v in data.dict().items() if v is not None}
    update_data["updated_at"] = datetime.now(timezone.utc)

    await db.service_zones.update_one(
        {"zone_id": zone_id},
        {"$set": update_data}
    )

    updated = await db.service_zones.find_one({"zone_id": zone_id}, {"_id": 0})
    return updated

@api_router.delete("/admin/service-zones/{zone_id}")
async def delete_service_zone(
    zone_id: str,
    current_user: User = Depends(require_admin)
):
    """Delete service zone"""
    result = await db.service_zones.delete_one({"zone_id": zone_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Service zone not found")

    return {"message": "Service zone deleted"}

@api_router.get("/admin/service-zones/{zone_id}/taskers")
async def get_zone_taskers(
    zone_id: str,
    current_user: User = Depends(require_admin)
):
    """Get taskers in a service zone"""
    zone = await db.service_zones.find_one({"zone_id": zone_id}, {"_id": 0})
    if not zone:
        raise HTTPException(status_code=404, detail="Service zone not found")

    # Get taskers who work in this zone
    taskers = await db.executor_profiles.find(
        {"service_zones": zone_id},
        {"_id": 0}
    ).to_list(100)

    # Enrich with user info
    for tasker in taskers:
        user = await db.users.find_one(
            {"user_id": tasker["user_id"]},
            {"_id": 0, "password_hash": 0, "plain_password": 0}
        )
        tasker["user"] = user

    return taskers

@api_router.post("/provider/service-zones/join")
async def join_service_zone(
    zone_id: str,
    current_user: User = Depends(get_current_user)
):
    """Provider joins a service zone"""
    if current_user.role not in [UserRole.PROVIDER, UserRole.ADMIN]:
        raise HTTPException(status_code=403, detail="Only providers can join zones")

    zone = await db.service_zones.find_one({"zone_id": zone_id})
    if not zone:
        raise HTTPException(status_code=404, detail="Service zone not found")

    if not zone.get("is_active"):
        raise HTTPException(status_code=400, detail="This zone is not active")

    # Add zone to provider's profile
    await db.executor_profiles.update_one(
        {"user_id": current_user.user_id},
        {"$addToSet": {"service_zones": zone_id}},
        upsert=True
    )

    # Increment active taskers count
    await db.service_zones.update_one(
        {"zone_id": zone_id},
        {"$inc": {"active_taskers": 1}}
    )

    return {"message": f"Joined zone: {zone['name']}"}

@api_router.post("/provider/service-zones/leave")
async def leave_service_zone(
    zone_id: str,
    current_user: User = Depends(get_current_user)
):
    """Provider leaves a service zone"""
    if current_user.role not in [UserRole.PROVIDER, UserRole.ADMIN]:
        raise HTTPException(status_code=403, detail="Only providers can leave zones")

    # Remove zone from provider's profile
    result = await db.executor_profiles.update_one(
        {"user_id": current_user.user_id},
        {"$pull": {"service_zones": zone_id}}
    )

    if result.modified_count > 0:
        # Decrement active taskers count
        await db.service_zones.update_one(
            {"zone_id": zone_id},
            {"$inc": {"active_taskers": -1}}
        )

    return {"message": "Left zone successfully"}

# ==================== JOB STATUS HISTORY ====================

async def log_status_change(
    job_id: str,
    job_type: str,
    old_status: Optional[str],
    new_status: str,
    changed_by: str,
    reason: Optional[str] = None,
    metadata: Dict[str, Any] = {}
):
    """Log job status change for audit trail"""
    history = {
        "history_id": f"hist_{uuid.uuid4().hex[:12]}",
        "job_id": job_id,
        "job_type": job_type,
        "old_status": old_status,
        "new_status": new_status,
        "changed_by": changed_by,
        "change_reason": reason,
        "metadata": metadata,
        "created_at": datetime.now(timezone.utc)
    }
    await db.job_status_history.insert_one(history)

@api_router.get("/admin/job-history/{job_id}")
async def get_job_history(
    job_id: str,
    current_user: User = Depends(require_admin)
):
    """Get status history for a job"""
    history = await db.job_status_history.find(
        {"job_id": job_id},
        {"_id": 0}
    ).sort("created_at", 1).to_list(100)

    # Add user info for each change
    for item in history:
        user = await db.users.find_one({"user_id": item["changed_by"]}, {"_id": 0, "password_hash": 0, "plain_password": 0})
        item["changed_by_user"] = user

    return history

# ==================== CMS ENDPOINTS ====================

@api_router.get("/cms/content")
async def get_cms_content(
    content_type: Optional[str] = None,
    category: Optional[str] = None,
    is_published: bool = True,
    language: str = "en",
    limit: int = 50
):
    """Get CMS content (public)"""
    query = {}
    if content_type:
        query["content_type"] = content_type
    if category:
        query["category"] = category
    if is_published:
        query["is_published"] = True

    content = await db.cms_content.find(query, {"_id": 0}).sort("sort_order", 1).to_list(limit)

    # Return localized content based on language
    if language == "uk":
        for item in content:
            if item.get("title_uk"):
                item["title"] = item["title_uk"]
            if item.get("content_uk"):
                item["content"] = item["content_uk"]

    return content

@api_router.get("/cms/content/{slug}")
async def get_cms_content_by_slug(slug: str, language: str = "en"):
    """Get single content by slug (public)"""
    content = await db.cms_content.find_one({"slug": slug, "is_published": True}, {"_id": 0})
    if not content:
        raise HTTPException(status_code=404, detail="Content not found")

    # Increment view count
    await db.cms_content.update_one(
        {"slug": slug},
        {"$inc": {"view_count": 1}}
    )

    # Localize
    if language == "uk":
        if content.get("title_uk"):
            content["title"] = content["title_uk"]
        if content.get("content_uk"):
            content["content"] = content["content_uk"]

    return content

@api_router.post("/admin/cms/content")
async def create_cms_content(
    data: CMSContentCreate,
    current_user: User = Depends(require_admin)
):
    """Admin creates CMS content"""
    # Check slug uniqueness
    existing = await db.cms_content.find_one({"slug": data.slug})
    if existing:
        raise HTTPException(status_code=400, detail="Slug already exists")

    content_id = f"cms_{uuid.uuid4().hex[:12]}"

    content = {
        "content_id": content_id,
        **data.dict(),
        "author_id": current_user.user_id,
        "view_count": 0,
        "created_at": datetime.now(timezone.utc),
        "updated_at": datetime.now(timezone.utc)
    }

    if data.is_published:
        content["published_at"] = datetime.now(timezone.utc)

    await db.cms_content.insert_one(content)
    content.pop("_id", None)

    return content

@api_router.get("/admin/cms/content")
async def admin_get_all_cms_content(
    content_type: Optional[str] = None,
    current_user: User = Depends(require_admin)
):
    """Admin gets all CMS content including drafts"""
    query = {}
    if content_type:
        query["content_type"] = content_type

    content = await db.cms_content.find(query, {"_id": 0}).sort("updated_at", -1).to_list(200)
    return content

@api_router.put("/admin/cms/content/{content_id}")
async def update_cms_content(
    content_id: str,
    data: CMSContentUpdate,
    current_user: User = Depends(require_admin)
):
    """Admin updates CMS content"""
    update_dict = data.dict(exclude_unset=True)
    update_dict["updated_at"] = datetime.now(timezone.utc)

    # Set published_at if publishing
    if data.is_published:
        existing = await db.cms_content.find_one({"content_id": content_id}, {"_id": 0})
        if existing and not existing.get("published_at"):
            update_dict["published_at"] = datetime.now(timezone.utc)

    result = await db.cms_content.update_one(
        {"content_id": content_id},
        {"$set": update_dict}
    )

    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Content not found")

    updated = await db.cms_content.find_one({"content_id": content_id}, {"_id": 0})
    return updated

@api_router.delete("/admin/cms/content/{content_id}")
async def delete_cms_content(
    content_id: str,
    current_user: User = Depends(require_admin)
):
    """Admin deletes CMS content"""
    result = await db.cms_content.delete_one({"content_id": content_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Content not found")
    return {"message": "Content deleted"}

# ==================== FAQ ENDPOINTS ====================

@api_router.get("/faq")
async def get_faqs(
    category: Optional[str] = None,
    language: str = "en"
):
    """Get published FAQs (public)"""
    query = {"is_published": True}
    if category:
        query["category"] = category

    faqs = await db.faqs.find(query, {"_id": 0}).sort("sort_order", 1).to_list(100)

    # Localize
    if language == "uk":
        for faq in faqs:
            if faq.get("question_uk"):
                faq["question"] = faq["question_uk"]
            if faq.get("answer_uk"):
                faq["answer"] = faq["answer_uk"]

    return faqs

@api_router.post("/admin/faq")
async def create_faq(
    data: FAQCreate,
    current_user: User = Depends(require_admin)
):
    """Admin creates FAQ"""
    faq_id = f"faq_{uuid.uuid4().hex[:12]}"

    faq = {
        "faq_id": faq_id,
        **data.dict(),
        "created_at": datetime.now(timezone.utc)
    }

    await db.faqs.insert_one(faq)
    faq.pop("_id", None)

    return faq

@api_router.get("/admin/faq")
async def admin_get_faqs(current_user: User = Depends(require_admin)):
    """Admin gets all FAQs"""
    faqs = await db.faqs.find({}, {"_id": 0}).sort("sort_order", 1).to_list(200)
    return faqs

@api_router.put("/admin/faq/{faq_id}")
async def update_faq(
    faq_id: str,
    data: FAQCreate,
    current_user: User = Depends(require_admin)
):
    """Admin updates FAQ"""
    update_dict = data.dict()

    result = await db.faqs.update_one(
        {"faq_id": faq_id},
        {"$set": update_dict}
    )

    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="FAQ not found")

    updated = await db.faqs.find_one({"faq_id": faq_id}, {"_id": 0})
    return updated

@api_router.delete("/admin/faq/{faq_id}")
async def delete_faq(
    faq_id: str,
    current_user: User = Depends(require_admin)
):
    """Admin deletes FAQ"""
    result = await db.faqs.delete_one({"faq_id": faq_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="FAQ not found")
    return {"message": "FAQ deleted"}

# ── Self-service account management ──────────────────────────────────────────

@api_router.delete("/users/me")
async def delete_my_account(current_user: User = Depends(get_current_user)):
    """User deletes their own account"""
    user_id = current_user.user_id
    await db.users.delete_one({"user_id": user_id})
    await db.user_sessions.delete_many({"user_id": user_id})
    await db.bookings.delete_many({"$or": [{"client_id": user_id}, {"provider_id": user_id}]})
    await db.tasks.delete_many({"provider_id": user_id})
    await db.reviews.delete_many({"$or": [{"client_id": user_id}, {"provider_id": user_id}]})
    await db.executor_profiles.delete_one({"user_id": user_id})
    return {"message": "Account deleted"}


class SupportMessage(BaseModel):
    email: str
    message: str


@api_router.post("/support/message")
async def send_support_message(data: SupportMessage):
    """Store support message"""
    await db.support_messages.insert_one({
        "email": data.email,
        "message": data.message,
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    return {"ok": True}


# ---------------------------------------------------------------------------
# AI: identify a service from a photo (public — works for guests)
# ---------------------------------------------------------------------------

# Maps free-text task keywords (what the AI tends to output, e.g. "Switch
# replacement") to the canonical provider skill names so provider search can
# match them. Order matters — first keyword hit wins.
_TASK_KEYWORD_SKILL = [
    (("switch", "outlet", "socket", "wiring", "wire", "lighting", "light fixture", "chandelier", "ceiling fan", "breaker", "electric", "fuse", "voltage"), "Electrical"),
    (("faucet", "leak", "pipe", "toilet", "drain", "sink", "water heater", "plumb", "valve", "clog", "tap"), "Plumbing"),
    (("paint", "primer", "repaint", "wall color"), "Painting"),
    (("tile", "grout", "backsplash"), "Tiling"),
    (("floor", "laminate", "hardwood", "vinyl plank"), "Flooring"),
    (("drywall", "plaster", "wall hole", "patch wall", "sheetrock"), "Drywall"),
    (("dishwasher", "washing machine", "dryer", "oven", "microwave", "refrigerator", "appliance"), "Appliance installation"),
    (("door", "hinge", "lock", "cabinet", "drawer", "furniture repair"), "Door & furniture repair"),
    (("tv mount", "mount tv", "mount the tv", "television mount", "wall mount tv"), "TV mounting"),
    (("assemble", "assembly", "ikea", "shelf", "wardrobe", "bookcase", "flat-pack"), "Furniture assembly"),
    (("network", "router", "wifi", "ethernet", "modem"), "Network setup"),
    (("lawn", "grass", "mow", "hedge", "garden", "weed"), "Lawn care"),
    (("snow", "shovel"), "Snow removal"),
    (("move", "moving", "haul", "junk removal", "packing"), "Moving help"),
]


def _resolve_canonical_skill(ai_skill: Optional[str], summary: Optional[str]) -> Optional[str]:
    """Map an AI-detected task/summary to a canonical provider skill name.

    Returns the original AI skill if no keyword matches (search still filters
    by category, so the result stays relevant)."""
    text = f"{ai_skill or ''} {summary or ''}".lower()
    if not text.strip():
        return ai_skill
    for keywords, skill in _TASK_KEYWORD_SKILL:
        if any(k in text for k in keywords):
            return skill
    return ai_skill


class AnalyzePhotoRequest(BaseModel):
    image_base64: Optional[str] = None
    images: Optional[List[str]] = None
    city: Optional[str] = None


@api_router.post("/ai/analyze-task-photo")
async def analyze_task_photo(req: AnalyzePhotoRequest):
    """Use GPT-4o vision to detect likely home services from one or more photos.
    Returns several ranked candidate services so the client can pick the right one."""
    key = os.environ.get("EMERGENT_LLM_KEY")
    if not key:
        raise HTTPException(status_code=503, detail="AI photo analysis is not configured")

    raw_imgs = list(req.images or [])
    if req.image_base64:
        raw_imgs.append(req.image_base64)
    imgs: List[str] = []
    for im in raw_imgs:
        s = (im or "").strip()
        if not s:
            continue
        if s.startswith("data:") and "," in s:
            s = s.split(",", 1)[1]
        imgs.append(s)
    imgs = imgs[:5]
    if not imgs:
        raise HTTPException(status_code=400, detail="At least one image is required")

    cats = await db.categories.find({"is_active": True}).to_list(100)
    if not cats:
        cats = await db.categories.find({}).to_list(100)
    cat_lines = "\n".join(f'- {c.get("category_id")}: {c.get("name")}' for c in cats)
    valid_ids = [c.get("category_id") for c in cats]

    system_message = (
        "You are a dispatcher for Ono-Fix, a US home-services marketplace. "
        "Given one or more photos from a client, identify the most likely home-service jobs shown. "
        "Return the 2-3 MOST LIKELY distinct service options, ranked from most to least likely, so the "
        "client can choose the correct one. For each option suggest a concrete service/skill, estimate "
        "how many hours the job typically takes for a pro, and write one short client-facing description. "
        "Use ONLY these category ids:\n" + cat_lines + "\n\n"
        "Respond with STRICT JSON only (no markdown, no prose) in this exact shape: "
        '{"candidates": [{"category_id": string (one of the ids above), "category_name": string, '
        '"skill": string (short, e.g. "Faucet repair"), "confidence": number (0-1), '
        '"estimated_hours_min": number, "estimated_hours_max": number, '
        '"summary": string (one sentence describing the task)}]}. '
        "Provide between 1 and 3 candidates. If the photos are unclear or unrelated to home services, "
        "return a single candidate with category_id \"other\" and a low confidence."
    )

    try:
        from emergentintegrations.llm.chat import LlmChat, UserMessage, ImageContent
        chat = LlmChat(
            api_key=key,
            session_id=f"vision-{uuid.uuid4().hex[:12]}",
            system_message=system_message,
        ).with_model("openai", "gpt-4o")
        message = UserMessage(
            text="Analyze these photo(s) and return the JSON described in the system message.",
            file_contents=[ImageContent(image_base64=i) for i in imgs],
        )
        raw = await chat.send_message(message)
    except Exception as e:
        logging.error(f"[AI] analyze-task-photo failed: {e}")
        raise HTTPException(status_code=502, detail="AI analysis failed. Please try again.")

    text = raw if isinstance(raw, str) else str(raw)
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if not m:
        raise HTTPException(status_code=502, detail="Could not interpret the AI response")
    try:
        parsed = json.loads(m.group(0))
    except Exception:
        raise HTTPException(status_code=502, detail="Could not parse the AI response")

    items = parsed.get("candidates")
    if not isinstance(items, list) or not items:
        # Fallback: maybe the model returned a single flat object
        items = [parsed]

    def _f(v, d):
        try:
            return float(v)
        except Exception:
            return d

    def _hours_label(a, b):
        fa, fb = f"{a:g}", f"{b:g}"
        return f"~{fa}–{fb} hr" if fa != fb else f"~{fa} hr"

    def _build(item: dict):
        category_id = item.get("category_id")
        if category_id not in valid_ids:
            category_id = "other" if "other" in valid_ids else (valid_ids[0] if valid_ids else "other")
        cat = next((c for c in cats if c.get("category_id") == category_id), None)
        category_name = (cat or {}).get("name") or item.get("category_name") or "Other"
        h_min = max(0.5, min(12.0, _f(item.get("estimated_hours_min"), 1.0)))
        h_max = max(h_min, min(12.0, _f(item.get("estimated_hours_max"), h_min + 1.0)))
        rate = _f((cat or {}).get("recommended_price"), 0) or 50.0
        commission = _f((cat or {}).get("commission_rate"), 0) or 15.0
        mult = 1.0 + commission / 100.0
        return {
            "detection": {
                "category_id": category_id,
                "category_name": category_name,
                "skill": _resolve_canonical_skill(item.get("skill"), item.get("summary")) or category_name,
                "detected_task": item.get("skill") or "",
                "confidence": round(_f(item.get("confidence"), 0.7), 2),
                "summary": item.get("summary") or "",
            },
            "estimate": {
                "hours_min": h_min, "hours_max": h_max,
                "hours_label": _hours_label(h_min, h_max),
                "price_min": round(rate * h_min * mult),
                "price_max": round(rate * h_max * mult),
                "currency": "USD", "hourly_rate": round(rate),
            },
        }

    candidates = [_build(it) for it in items if isinstance(it, dict)][:3]
    candidates.sort(key=lambda c: c["detection"]["confidence"], reverse=True)
    if not candidates:
        raise HTTPException(status_code=502, detail="Could not interpret the AI response")

    top = candidates[0]
    return {
        "candidates": candidates,
        "detection": top["detection"],  # backward compatibility
        "estimate": top["estimate"],
    }


@api_router.get("/seo/sitemap.xml")
async def seo_sitemap():
    """Dynamically generated sitemap including all active service categories."""
    from fastapi.responses import Response
    base = "https://ono-fix.com"
    def _day(v):
        if isinstance(v, datetime):
            return v.strftime("%Y-%m-%d")
        return str(v)[:10] if v and len(str(v)) >= 10 else None

    urls = [
        (f"{base}/", "1.0", "daily", None),
        (f"{base}/terms", "0.3", "yearly", None),
        (f"{base}/privacy", "0.3", "yearly", None),
    ]
    try:
        cats = await db.categories.find({"is_active": True}).to_list(200)
        if not cats:
            cats = await db.categories.find({}).to_list(200)
        seen_slugs = set()
        for c in cats:
            if c.get("parent_id"):
                continue  # only top-level categories get a landing page
            slug = _category_slug(c)
            if slug and slug not in seen_slugs:
                seen_slugs.add(slug)
                urls.append((f"{base}/services/{slug}", "0.8", "weekly", None))
    except Exception:
        pass

    # Blog index + all published articles (server-rendered for SEO)
    try:
        blog_posts = await db.blog_posts.find(
            {"is_published": True}, {"_id": 0, "slug": 1, "post_id": 1, "created_at": 1, "updated_at": 1, "published_at": 1}
        ).sort("created_at", -1).limit(500).to_list(500)
        days = [_day(bp.get("published_at") or bp.get("created_at")) for bp in blog_posts]
        latest = max([d for d in days if d] or [None]) if blog_posts else None
        urls.append((f"{base}/blog", "0.7", "daily", latest))
        if latest:
            urls[0] = (f"{base}/", "1.0", "daily", latest)
        for bp, d in zip(blog_posts, days):
            s = bp.get("slug") or bp.get("post_id")
            if s:
                urls.append((f"{base}/blog/{s}", "0.7", "weekly", d))
    except Exception:
        pass

    # Tasker profile pages (server-rendered for SEO)
    try:
        _seo_taskers = await _seo_load_taskers(None)
        if _seo_taskers:
            urls.append((f"{base}/taskers", "0.7", "daily", None))
            for _t in _seo_taskers:
                urls.append((f"{base}/taskers/{_t['slug']}", "0.6", "weekly", None))
    except Exception:
        pass

    items = "".join(
        f"<url><loc>{loc}</loc>{f'<lastmod>{lm}</lastmod>' if lm else ''}"
        f"<changefreq>{cf}</changefreq><priority>{pr}</priority></url>"
        for loc, pr, cf, lm in urls
    )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f"{items}</urlset>"
    )
    return Response(content=xml, media_type="application/xml")


@api_router.get("/seo/robots.txt")
async def seo_robots():
    from fastapi.responses import Response
    body = (
        "User-agent: *\nAllow: /\n"
        "Disallow: /admin\nDisallow: /admin-chat\nDisallow: /my-profile\nDisallow: /payout-setup\n"
        "Disallow: /payment-success\nDisallow: /payment-cancelled\nDisallow: /verify-email\n"
        "Disallow: /verify-phone\nDisallow: /notifications\nDisallow: /support-chat\n"
        "Disallow: /task-chat\nDisallow: /messages\nDisallow: /executor/\n"
        "Disallow: /*?category=\n\n"
        "Sitemap: https://ono-fix.com/sitemap.xml\n"
    )
    return Response(content=body, media_type="text/plain")


# ─── Homepage hero slides (admin-managed, seasonal) ───────────────────────
_STORAGE_URL = ((os.environ.get("INTEGRATION_PROXY_URL") or "").strip() or "https://integrations.emergentagent.com").rstrip("/") + "/objstore/api/v1/storage"
_storage_key: Optional[str] = None


async def _storage_init(force: bool = False) -> str:
    global _storage_key
    if _storage_key and not force:
        return _storage_key
    async with httpx.AsyncClient(timeout=30) as hc:
        r = await hc.post(f"{_STORAGE_URL}/init", json={"emergent_key": os.environ.get("EMERGENT_LLM_KEY")})
        r.raise_for_status()
        _storage_key = r.json()["storage_key"]
    return _storage_key


async def _storage_request(method: str, path: str, **kw) -> httpx.Response:
    for attempt in (0, 1):
        key = await _storage_init(force=attempt == 1)
        headers = {"X-Storage-Key": key, **kw.pop("headers", {})}
        async with httpx.AsyncClient(timeout=120) as hc:
            r = await hc.request(method, f"{_STORAGE_URL}/objects/{path}", headers=headers, **kw)
        if r.status_code != 404 or attempt == 1:
            r.raise_for_status()
            return r
    return r


_HERO_MIME = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}


def _decode_hero_image(raw: str) -> Tuple[bytes, str]:
    mime = "image/jpeg"
    if raw.startswith("data:"):
        head, raw = raw.split(",", 1)
        mime = head[5:].split(";")[0] or mime
    if mime not in _HERO_MIME:
        raise HTTPException(status_code=422, detail="Only JPEG, PNG or WEBP images are allowed")
    try:
        data = b64mod.b64decode(raw, validate=True)
    except Exception:
        raise HTTPException(status_code=422, detail="Invalid image data")
    if not (data[:3] == b"\xff\xd8\xff" or data[:8] == b"\x89PNG\r\n\x1a\n" or (data[:4] == b"RIFF" and data[8:12] == b"WEBP")):
        raise HTTPException(status_code=422, detail="Only JPEG, PNG or WEBP images are allowed")
    if len(data) > 8 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Image is too large (max 8 MB)")
    return data, mime


def _valid_date(v: Any) -> Optional[str]:
    if not v:
        return None
    try:
        return datetime.strptime(str(v)[:10], "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError:
        raise HTTPException(status_code=422, detail="Dates must be YYYY-MM-DD")


def _hero_out(d: dict) -> dict:
    return {
        "slide_id": d["slide_id"], "tag": d.get("tag", ""), "title": d.get("title", ""),
        "accent": d.get("accent", ""), "active": bool(d.get("active", True)),
        "start_date": d.get("start_date"), "end_date": d.get("end_date"),
        "order": d.get("order", 0), "category_id": d.get("category_id"),
        "image_url": f"/api/hero-slides/image/{d['slide_id']}?v={d.get('image_version', 1)}",
    }


async def _hero_fields(payload: Dict[str, Any], doc: dict) -> dict:
    for k, limit in (("tag", 40), ("title", 80), ("accent", 80)):
        if k in payload:
            doc[k] = str(payload[k] or "").strip()[:limit]
    if "active" in payload:
        doc["active"] = bool(payload["active"])
    if "category_id" in payload:
        cid = (str(payload["category_id"] or "").strip()[:60]) or None
        if cid and not await db.categories.find_one({"category_id": cid, "is_active": {"$ne": False}}, {"_id": 1}):
            raise HTTPException(status_code=422, detail="Unknown category")
        doc["category_id"] = cid
    if "order" in payload:
        try:
            doc["order"] = int(payload["order"] or 0)
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail="Order must be a number")
    if "start_date" in payload:
        doc["start_date"] = _valid_date(payload["start_date"])
    if "end_date" in payload:
        doc["end_date"] = _valid_date(payload["end_date"])
    if doc.get("start_date") and doc.get("end_date") and doc["start_date"] > doc["end_date"]:
        raise HTTPException(status_code=422, detail="End date must be after start date")
    if payload.get("image_base64"):
        data, mime = _decode_hero_image(payload["image_base64"])
        path = f"onofix/hero/{doc['slide_id']}/{uuid.uuid4().hex}.{_HERO_MIME[mime]}"
        try:
            await _storage_request("PUT", path, content=data, headers={"Content-Type": mime})
        except Exception as e:
            logger.error(f"Hero image upload failed: {e}")
            raise HTTPException(status_code=502, detail="Image upload failed, please try again")
        doc["image_path"], doc["image_mime"] = path, mime
        doc["image_version"] = int(doc.get("image_version", 0)) + 1
    return doc


@api_router.get("/hero-slides")
async def public_hero_slides():
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    q = {
        "is_deleted": {"$ne": True}, "active": True, "image_path": {"$exists": True},
        "$and": [
            {"$or": [{"start_date": None}, {"start_date": {"$lte": today}}]},
            {"$or": [{"end_date": None}, {"end_date": {"$gte": today}}]},
        ],
    }
    docs = await db.hero_slides.find(q, {"_id": 0}).sort([("order", 1), ("created_at", 1)]).to_list(20)
    return {"slides": [_hero_out(d) for d in docs]}


@api_router.get("/hero-slides/image/{slide_id}")
async def hero_slide_image(slide_id: str):
    d = await db.hero_slides.find_one({"slide_id": slide_id, "is_deleted": {"$ne": True}}, {"_id": 0, "image_path": 1, "image_mime": 1})
    if not d or not d.get("image_path"):
        raise HTTPException(status_code=404, detail="Image not found")
    try:
        r = await _storage_request("GET", d["image_path"])
    except Exception:
        raise HTTPException(status_code=404, detail="Image not found")
    return Response(content=r.content, media_type=d.get("image_mime") or "image/jpeg",
                    headers={"Cache-Control": "public, max-age=86400"})


@api_router.get("/admin/hero-slides")
async def admin_list_hero_slides(current_user: User = Depends(require_admin)):
    docs = await db.hero_slides.find({"is_deleted": {"$ne": True}}, {"_id": 0}).sort([("order", 1), ("created_at", 1)]).to_list(100)
    return {"slides": [_hero_out(d) for d in docs]}


@api_router.post("/admin/hero-slides")
async def admin_create_hero_slide(payload: Dict[str, Any] = Body(default={}), current_user: User = Depends(require_admin)):
    if not payload.get("image_base64"):
        raise HTTPException(status_code=422, detail="Please add a photo")
    if not str(payload.get("title") or "").strip():
        raise HTTPException(status_code=422, detail="Please add a title")
    doc = {"slide_id": f"hero_{uuid.uuid4().hex[:12]}", "active": True, "order": 0,
           "start_date": None, "end_date": None, "is_deleted": False,
           "created_at": datetime.now(timezone.utc).isoformat()}
    doc = await _hero_fields(payload, doc)
    await db.hero_slides.insert_one(dict(doc))
    return _hero_out(doc)


@api_router.put("/admin/hero-slides/{slide_id}")
async def admin_update_hero_slide(slide_id: str, payload: Dict[str, Any] = Body(default={}), current_user: User = Depends(require_admin)):
    doc = await db.hero_slides.find_one({"slide_id": slide_id, "is_deleted": {"$ne": True}}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="Slide not found")
    doc = await _hero_fields(payload, doc)
    await db.hero_slides.update_one({"slide_id": slide_id}, {"$set": doc})
    return _hero_out(doc)


@api_router.delete("/admin/hero-slides/{slide_id}")
async def admin_delete_hero_slide(slide_id: str, current_user: User = Depends(require_admin)):
    r = await db.hero_slides.update_one({"slide_id": slide_id, "is_deleted": {"$ne": True}}, {"$set": {"is_deleted": True}})
    if not r.matched_count:
        raise HTTPException(status_code=404, detail="Slide not found")
    return {"ok": True}


# Include the router in the main app
# ─── Pro photos in object storage (instead of base64 inside Mongo docs) ───
_MEDIA_MAX_SIDE = 1920          # sharp on phones and PC screens
_MEDIA_JPEG_QUALITY = 82
_MAX_PHOTOS_PER_SKILL = 15
_MAX_PORTFOLIO_PHOTOS = 30
_media_cache: Dict[str, tuple] = {}
_seen_public_base: Optional[str] = None


def _public_base(request: Optional[Request] = None) -> Optional[str]:
    global _seen_public_base
    dom = (os.environ.get("RAILWAY_PUBLIC_DOMAIN") or "").strip()
    if dom:
        return f"https://{dom}"
    if request is not None:
        _seen_public_base = _avatar_base_url(request)
    return _seen_public_base


def _compress_image(data: bytes, mime: str) -> Tuple[bytes, str]:
    try:
        from PIL import Image, ImageOps
        import io
        im = Image.open(io.BytesIO(data))
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            bg = Image.new("RGB", im.size, (255, 255, 255))
            bg.paste(im, mask=im.split()[-1])
            im = bg
        elif im.mode != "RGB":
            im = im.convert("RGB")
        im.thumbnail((_MEDIA_MAX_SIDE, _MEDIA_MAX_SIDE))
        out = io.BytesIO()
        im.save(out, "JPEG", quality=_MEDIA_JPEG_QUALITY, optimize=True, progressive=True)
        b = out.getvalue()
        return (b, "image/jpeg") if len(b) < len(data) or mime not in ("image/jpeg", "image/png", "image/webp") else (data, mime)
    except Exception:
        return data, mime


_photo_storage_cache: Dict[str, Any] = {"at": 0.0, "enabled": False}


async def _photo_storage_enabled() -> bool:
    """Admin switch (default OFF): keep photos in the DB, or upload them to object storage."""
    if _time.monotonic() - _photo_storage_cache["at"] > 60:
        doc = await db.app_settings.find_one({"setting_id": "photo_storage"}, {"_id": 0, "enabled": 1}) or {}
        _photo_storage_cache.update({"at": _time.monotonic(), "enabled": bool(doc.get("enabled"))})
    return _photo_storage_cache["enabled"]


def _needs_compress(raw: bytes, mime: str) -> bool:
    if mime != "image/jpeg" or len(raw) > 450_000:
        return True
    try:
        from PIL import Image
        import io
        return max(Image.open(io.BytesIO(raw)).size) > _MEDIA_MAX_SIDE
    except Exception:
        return False


async def _store_data_uri(value: Any, folder: str, base: Optional[str]) -> Any:
    """Compress inline data:image photos; upload them only when admin enabled storage."""
    if not (isinstance(value, str) and value.startswith("data:")):
        return value
    try:
        mime, raw = _data_uri_bytes(value)
    except Exception:
        return value
    use_storage = bool(base) and await _photo_storage_enabled()
    if not use_storage and not _needs_compress(raw, mime):
        return value
    data, mime = await asyncio.to_thread(_compress_image, raw, mime)
    if not use_storage:
        return f"data:{mime};base64," + b64mod.b64encode(data).decode() if len(data) < len(raw) else value
    ext = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}.get(mime, "jpg")
    path = f"onofix/{folder}/{uuid.uuid4().hex}.{ext}"
    try:
        await _storage_request("PUT", path, content=data, headers={"Content-Type": mime})
    except Exception as e:
        # Never lose a photo: keep it inline if storage is unavailable.
        logger.warning("media upload failed, keeping inline: %s", e)
        _image_migration_state["last_upload_error"] = str(e)[:200]
        return value
    return f"{base}/api/media/{path}"


async def _externalize_profile_photos(doc: Dict[str, Any], uid: str, base: Optional[str], trim: bool = True):
    """Move inline photos of an executor-profile payload to storage (in place)."""
    if isinstance(doc.get("portfolio_photos"), list):
        photos = doc["portfolio_photos"][:_MAX_PORTFOLIO_PHOTOS] if trim else doc["portfolio_photos"]
        doc["portfolio_photos"] = [await _store_data_uri(p, f"pros/{uid}/portfolio", base) for p in photos]
    if isinstance(doc.get("skills"), list):
        new_skills = []
        for sk in doc["skills"]:
            if isinstance(sk, dict) and isinstance(sk.get("photos"), list):
                sk = dict(sk)
                photos = sk["photos"][:_MAX_PHOTOS_PER_SKILL] if trim else sk["photos"]
                out = []
                for ph in photos:
                    if isinstance(ph, dict):
                        ph = {**ph, "uri": await _store_data_uri(ph.get("uri"), f"pros/{uid}/skills", base)}
                    else:
                        ph = await _store_data_uri(ph, f"pros/{uid}/skills", base)
                    out.append(ph)
                sk["photos"] = out
            new_skills.append(sk)
        doc["skills"] = new_skills


@api_router.get("/media/{path:path}")
async def get_media(path: str):
    if not path.startswith("onofix/") or ".." in path:
        raise HTTPException(status_code=404, detail="Not found")
    hit = _media_cache.get(path)
    if not hit:
        try:
            r = await _storage_request("GET", path)
        except Exception:
            raise HTTPException(status_code=404, detail="Not found")
        hit = (r.headers.get("Content-Type") or "image/jpeg", r.content)
        if sum(len(x[1]) for x in _media_cache.values()) > 150_000_000:
            _media_cache.clear()
        _media_cache[path] = hit
    return Response(content=hit[1], media_type=hit[0], headers={"Cache-Control": "public, max-age=31536000, immutable"})


_image_migration_state: Dict[str, Any] = {"running": False}


async def _migrate_inline_images():
    """Idempotent: moves existing base64 pro photos/avatars to storage, one doc at a time."""
    if _image_migration_state.get("running"):
        return
    base = _public_base()
    storage = await _photo_storage_enabled()
    if storage and not base:
        logger.info("image migration: no public base URL yet, will retry")
        return
    st = _image_migration_state
    st.update({"running": True, "mode": "storage" if storage else "compress", "profiles": 0, "users": 0,
               "errors": 0, "started_at": datetime.now(timezone.utc).isoformat()})
    _skip = {} if storage else {"photos_optimized": {"$ne": True}}
    try:
        ids = await db.executor_profiles.find(
            {"$or": [{"portfolio_photos": {"$regex": "^data:"}}, {"skills.photos.uri": {"$regex": "^data:"}}], **_skip},
            {"_id": 0, "user_id": 1}).to_list(5000)
        for row in ids:
            uid = row.get("user_id")
            try:
                doc = await db.executor_profiles.find_one({"user_id": uid}, {"_id": 0, "portfolio_photos": 1, "skills": 1, "updated_at": 1})
                if not doc:
                    continue
                old_updated = doc.get("updated_at")
                await _externalize_profile_photos(doc, uid, base, trim=False)
                res = await db.executor_profiles.update_one(
                    {"user_id": uid, "updated_at": old_updated},
                    {"$set": {"portfolio_photos": doc.get("portfolio_photos", []), "skills": doc.get("skills", []),
                              "photos_optimized": True}})
                st["profiles"] += res.modified_count
            except Exception as e:
                st["errors"] += 1
                logger.warning("image migration profile %s failed: %s", uid, e)
        _uskip = {} if storage else {"picture_optimized": {"$ne": True}}
        users = await db.users.find({"picture": {"$regex": "^data:"}, **_uskip}, {"_id": 0, "user_id": 1}).to_list(10000)
        for row in users:
            uid = row.get("user_id")
            try:
                u = await db.users.find_one({"user_id": uid}, {"_id": 0, "picture": 1})
                pic = (u or {}).get("picture")
                url = await _store_data_uri(pic, f"avatars/{uid}", base)
                res = await db.users.update_one({"user_id": uid, "picture": pic}, {"$set": {"picture": url, "picture_optimized": True}})
                st["users"] += res.modified_count if url != pic else 0
            except Exception as e:
                st["errors"] += 1
                logger.warning("image migration user %s failed: %s", uid, e)
        logger.info("image migration done: %s", st)
    finally:
        st["running"] = False
        st["finished_at"] = datetime.now(timezone.utc).isoformat()


async def _image_migration_loop():
    await asyncio.sleep(60)
    for _ in range(12):
        try:
            await _migrate_inline_images()
            if _image_migration_state.get("finished_at"):
                return
        except Exception as e:
            logger.warning("image migration loop: %s", e)
        await asyncio.sleep(300)


@api_router.post("/admin/migrate-images")
async def admin_migrate_images(request: Request, current_user: User = Depends(require_admin)):
    _public_base(request)
    if not _image_migration_state.get("running"):
        asyncio.create_task(_migrate_inline_images())
    return {"started": True}


@api_router.get("/admin/migrate-images")
async def admin_migrate_images_status(current_user: User = Depends(require_admin)):
    return {**_image_migration_state, "storage_enabled": await _photo_storage_enabled()}


@api_router.put("/admin/photo-storage")
async def admin_set_photo_storage(payload: Dict[str, Any] = Body(...), current_user: User = Depends(require_admin)):
    enabled = bool(payload.get("enabled"))
    await db.app_settings.update_one({"setting_id": "photo_storage"},
                                     {"$set": {"enabled": enabled, "updated_at": datetime.now(timezone.utc).isoformat()}}, upsert=True)
    _photo_storage_cache.update({"at": _time.monotonic(), "enabled": enabled})
    return {"enabled": enabled}



app.include_router(api_router)

# Test endpoint for connectivity
@app.get("/api/test")
async def test_connection():
    return {
        "status": "ok",
        "message": "Backend is working!",
        "timestamp": datetime.now(timezone.utc).isoformat()
    }

@app.get("/health")
async def health_check():
    return {"status": "healthy"}

# Build/version marker — bumps on every deploy so we can confirm what's live.
BUILD_VERSION = os.environ.get("BUILD_VERSION", "dev")
BUILD_SHA = os.environ.get("BUILD_SHA", "unknown")
BUILD_TIME = os.environ.get("BUILD_TIME", "unknown")

@app.get("/api/version")
async def get_version():
    return {
        "version": BUILD_VERSION,
        "sha": BUILD_SHA,
        "build_time": BUILD_TIME,
        # known-feature flags so we can verify the deployed code surface
        "features": {
            "pending_acceptance": True,
            "integration_keys": True,
            "category_optional_str": True,
            "stripe_connect_payouts": True,
        },
    }

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

@app.on_event("startup")
async def startup_event():
    """Start background tasks on app startup."""
    asyncio.create_task(_ensure_indexes())
    asyncio.create_task(_auto_cleanup_loop())
    asyncio.create_task(_create_seed_accounts())
    asyncio.create_task(_seed_default_categories())
    asyncio.create_task(_telegram_poll_loop())
    asyncio.create_task(_soro_rss_loop())
    asyncio.create_task(_unaccepted_task_loop())
    asyncio.create_task(_migrate_client_notifications())
    asyncio.create_task(_image_migration_loop())


async def _migrate_client_notifications():
    """One-time: existing clients were created with all channels OFF. Flip those
    all-off clients to opt-out (ON) so they receive chat/order notifications
    like providers. Runs once (guarded by an app_settings flag)."""
    try:
        flag = await db.app_settings.find_one({"setting_id": "client_notif_migrated"})
        if flag:
            return
        res = await db.users.update_many(
            {"role": "client", "notification_prefs.email": False, "notification_prefs.telegram": False,
             "notification_prefs.push": False, "notification_prefs.sms": False},
            {"$set": {"notification_prefs": {}}},
        )
        await db.app_settings.update_one(
            {"setting_id": "client_notif_migrated"},
            {"$set": {"done_at": datetime.now(timezone.utc).isoformat(), "modified": res.modified_count}},
            upsert=True,
        )
        logger.info("client notification migration: %s clients enabled", res.modified_count)
    except Exception as e:
        logger.warning("client notif migration failed: %s", e)


async def _unaccepted_task_loop():
    """Every 15 min: remind providers about unaccepted tasks at 12h (email+Telegram
    via notify_user) and auto-pause their account (remove from search) at 24h."""
    await asyncio.sleep(45)
    while True:
        try:
            now = datetime.now(timezone.utc)
            tasks = await db.tasks.find(
                {"status": "pending_acceptance", "provider_id": {"$nin": [None, ""]}}, {"_id": 0},
            ).to_list(500)
            for t in tasks:
                dt = _to_utc_dt(t.get("created_at"))
                if not dt:
                    continue
                age_h = (now - dt).total_seconds() / 3600.0
                pid = t.get("provider_id")
                title = t.get("title") or "a task"
                if age_h >= 12 and not t.get("reminder_12h_sent"):
                    try:
                        await notify_user(
                            pid, "task_reminder", "Unaccepted task waiting",
                            f"You still haven't accepted \"{title}\". Please Accept or Decline it — "
                            f"your account will be paused (removed from search) if it stays unaccepted for 24 hours.",
                            related_id=t.get("task_id"), related_type="task",
                        )
                    except Exception:
                        pass
                    await db.tasks.update_one({"task_id": t["task_id"]}, {"$set": {"reminder_12h_sent": True}})
                if age_h >= 24:
                    u = await db.users.find_one({"user_id": pid}, {"_id": 0, "search_paused": 1})
                    if not (u and u.get("search_paused")):
                        await db.users.update_one({"user_id": pid}, {"$set": {
                            "search_paused": True, "paused_reason": "auto_unaccepted",
                            "paused_at": now.isoformat(),
                        }})
                        try:
                            await notify_user(
                                pid, "account_paused", "Your account was paused",
                                "You didn't accept a task within 24 hours, so your account was removed from search. "
                                "Open the app and tap Reactivate to appear in search again.",
                                related_id=t.get("task_id"), related_type="task",
                            )
                        except Exception:
                            pass
        except Exception as e:
            logger.warning("unaccepted_task_loop: %s", e)
        await asyncio.sleep(900)


async def _ensure_indexes():
    """Create DB indexes for the hot query paths. Idempotent & safe to re-run.
    Biggest single performance win — without these, every query is a full scan."""
    try:
        specs = [
            ("users", [("user_id", 1)]),
            ("users", [("email", 1)]),
            ("users", [("role", 1)]),
            ("executor_profiles", [("user_id", 1)]),
            ("availability_slots", [("user_id", 1), ("is_active", 1)]),
            ("bookings", [("provider_id", 1), ("category", 1), ("status", 1)]),
            ("bookings", [("client_id", 1)]),
            ("bookings", [("booking_id", 1)]),
            ("bookings", [("status", 1)]),
            ("reviews", [("provider_id", 1)]),
            ("reviews", [("booking_id", 1)]),
            ("tasks", [("provider_id", 1), ("status", 1)]),
            ("tasks", [("task_id", 1)]),
            ("tasks", [("client_id", 1)]),
            ("categories", [("category_id", 1)]),
            ("notifications", [("user_id", 1), ("created_at", -1)]),
            ("messages", [("booking_id", 1)]),
            ("messages", [("task_id", 1)]),
            ("sessions", [("session_token", 1)]),
            ("user_sessions", [("session_token", 1)]),
            ("offers", [("booking_id", 1)]),
            ("telegram_link_codes", [("code", 1)]),
            ("waitlist", [("category", 1)]),
        ]
        for coll, keys in specs:
            try:
                await db[coll].create_index(keys, background=True)
            except Exception as e:
                logger.warning("index %s %s failed: %s", coll, keys, e)
        logger.info("DB indexes ensured")
    except Exception as e:
        logger.warning("ensure_indexes failed: %s", e)



async def _telegram_poll_loop():
    """Webhook-free Telegram updates via long polling. Runs only when a bot
    token is configured. Removes any existing webhook first (getUpdates and
    webhooks are mutually exclusive), then processes /start <code> linking."""
    offset = None
    webhook_cleared = False
    await asyncio.sleep(4)
    if os.environ.get("ENABLE_TELEGRAM_POLLING", "true").lower() != "true":
        logger.info("Telegram polling disabled via ENABLE_TELEGRAM_POLLING")
        return
    while True:
        try:
            token = await _resolve_telegram_token()
            if not token:
                await asyncio.sleep(30)
                continue
            if not webhook_cleared:
                try:
                    async with httpx.AsyncClient(timeout=10.0) as http:
                        await http.post(f"https://api.telegram.org/bot{token}/deleteWebhook")
                    webhook_cleared = True
                except Exception:
                    pass
            async with httpx.AsyncClient(timeout=40.0) as http:
                params: Dict[str, Any] = {"timeout": 30, "allowed_updates": '["message"]'}
                if offset is not None:
                    params["offset"] = offset
                r = await http.get(f"https://api.telegram.org/bot{token}/getUpdates", params=params)
            if r.status_code == 409:
                # Another poller/webhook is active — back off.
                await asyncio.sleep(15)
                continue
            if r.status_code != 200:
                await asyncio.sleep(5)
                continue
            for upd in (r.json() or {}).get("result", []):
                offset = upd["update_id"] + 1
                try:
                    await _process_telegram_update(upd)
                except Exception as e:
                    logger.warning("Telegram update processing failed: %s", e)
        except Exception as e:
            logger.warning("Telegram poll loop error: %s", e)
            await asyncio.sleep(5)


async def _seed_default_categories():
    """Seed the built-in service categories on first startup so admins can edit
    them (commission %, recommended price, cover image, etc.).

    Idempotent: a category is only inserted if no category with the same
    `category_id` already exists. Safe to run on every startup.
    """
    await asyncio.sleep(3)  # give DB connection time to come up

    DEFAULT_CATEGORIES = [
        {
            "category_id": "assembly",
            "name": "Furniture Assembly",
            "description": "IKEA, office furniture, beds, wardrobes, shelf mounting, and appliance installation",
            "icon": "cube-outline",
            "commission_rate": 15.0,
            "recommended_price": 30.0,
        },
        {
            "category_id": "cleaning",
            "name": "Cleaning",
            "description": "House, deep, and office cleaning, window washing, and carpet cleaning",
            "icon": "sparkles-outline",
            "commission_rate": 15.0,
            "recommended_price": 25.0,
        },
        {
            "category_id": "home_improvements",
            "name": "Home Repair",
            "description": "Appliance installation, door repair, painting, tiling, plumbing, and electrical",
            "icon": "hammer-outline",
            "commission_rate": 15.0,
            "recommended_price": 40.0,
        },
        {
            "category_id": "moving",
            "name": "Moving & Delivery",
            "description": "Moving help, packing, furniture moving, delivery, and junk removal",
            "icon": "car-outline",
            "commission_rate": 15.0,
            "recommended_price": 35.0,
        },
        {
            "category_id": "outdoor",
            "name": "Outdoor Work",
            "description": "Lawn care, snow removal, gardening, pressure washing, and fence installation",
            "icon": "leaf-outline",
            "commission_rate": 15.0,
            "recommended_price": 30.0,
        },
        {
            "category_id": "personal",
            "name": "Personal Assistance",
            "description": "Errands, shopping assistant, pet care, and senior care",
            "icon": "person-outline",
            "commission_rate": 15.0,
            "recommended_price": 20.0,
        },
        {
            "category_id": "it_tech",
            "name": "IT & Tech",
            "description": "Computer and Smart TV setup, phone repair, networking, and data recovery",
            "icon": "laptop-outline",
            "commission_rate": 15.0,
            "recommended_price": 35.0,
        },
        {
            "category_id": "events",
            "name": "Events & Parties",
            "description": "Event setup, photography, kitchen help, and bartending",
            "icon": "balloon-outline",
            "commission_rate": 15.0,
            "recommended_price": 30.0,
        },
        {
            "category_id": "other",
            "name": "Other",
            "description": "Handyman, tutoring, translation, and driving",
            "icon": "ellipsis-horizontal-outline",
            "commission_rate": 15.0,
            "recommended_price": 25.0,
        },
    ]

    try:
        created = 0
        healed = 0
        for c in DEFAULT_CATEGORIES:
            existing = await db.categories.find_one({"category_id": c["category_id"]})
            if existing:
                # Heal legacy/default rows so copy changes (e.g. localization) propagate.
                if existing.get("is_default"):
                    updates = {}
                    for field in ("name", "description", "icon", "color", "emoji"):
                        if field in c and existing.get(field) != c[field]:
                            updates[field] = c[field]
                    if updates:
                        await db.categories.update_one(
                            {"category_id": c["category_id"]}, {"$set": updates}
                        )
                        healed += 1
                continue
            doc = {
                **c,
                "image": None,
                "parent_id": None,
                "is_active": True,
                "created_at": datetime.now(timezone.utc),
                "is_default": True,
            }
            await db.categories.insert_one(doc)
            created += 1
        if created:
            print(f"[SEED] Seeded {created} default categories.")
        if healed:
            print(f"[SEED] Healed {healed} default category copies (localization).")
        if not created and not healed:
            print("[SEED] Default categories already present.")
    except Exception as e:
        print(f"[SEED] Failed to seed default categories: {e}")

async def _create_seed_accounts():
    """Create default seed accounts (admin, provider, client) if they don't exist."""
    await asyncio.sleep(2)  # Wait for DB connection to be ready

    seed_users = [
        {
            "email": "admin@handyhub.com",
            "password": "Admin2024!",
            "name": "Administrator",
            "role": UserRole.ADMIN,
            "phone": "+380000000001",
        },
        {
            "email": "provider@handyhub.com",
            "password": "Provider2024!",
            "name": "Test Pro",
            "role": UserRole.PROVIDER,
            "phone": "+380000000002",
        },
        {
            "email": "client@handyhub.com",
            "password": "Client2024!",
            "name": "Test Client",
            "role": UserRole.CLIENT,
            "phone": "+380000000003",
        },
    ]

    for seed in seed_users:
        existing = await db.users.find_one({"email": seed["email"]})
        if not existing:
            user_id = f"user_{uuid.uuid4().hex[:12]}"
            user = User(
                user_id=user_id,
                email=seed["email"],
                name=seed["name"],
                role=seed["role"],
                phone=seed["phone"],
                password_hash=hash_password(seed["password"])
            )
            user_dict = user.dict()
            user_dict["plain_password"] = seed["password"]
            await db.users.insert_one(user_dict)
            print(f"[SEED] Created {seed['role']} account: {seed['email']}")
        else:
            print(f"[SEED] Account already exists: {seed['email']}")

    print("[SEED] Seed accounts check complete.")

@app.on_event("shutdown")
async def shutdown_db_client():
    client.close()
