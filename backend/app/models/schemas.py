from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from app.utils.validators import validate_and_normalize_phone


def _require_non_empty(value: str, field_name: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} cannot be empty")
    return cleaned


class BulkRule(BaseModel):
    min_quantity: float = Field(..., gt=0, description="Minimum quantity for bulk pricing")
    unit_price: float = Field(..., ge=0, description="Discounted unit price when threshold is met")
    description: Optional[str] = None


class ProductCreate(BaseModel):
    store_id: str = Field(default="STORE-001", min_length=1, max_length=64)
    sku: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=200)
    aliases: list[str] = Field(default_factory=list)
    category: str = Field(default="General", max_length=100)
    brand: str = Field(default="Generic", max_length=100)
    unit: str = Field(..., min_length=1, max_length=32)
    price: float = Field(..., ge=0)
    bulk_rules: list[BulkRule] = Field(default_factory=list)
    stock_quantity: float = Field(default=0, ge=0)
    low_stock_threshold: float = Field(default=5, ge=0)
    is_active: bool = True

    @field_validator("sku")
    @classmethod
    def normalize_sku(cls, v: str) -> str:
        return _require_non_empty(v, "sku").upper()

    @field_validator("name", "unit", "category", "brand")
    @classmethod
    def strip_text(cls, v: str, info) -> str:
        return _require_non_empty(v, info.field_name)

    @field_validator("aliases")
    @classmethod
    def normalize_aliases(cls, v: list[str]) -> list[str]:
        seen: list[str] = []
        for alias in v:
            cleaned = alias.strip().lower()
            if cleaned and cleaned not in seen:
                seen.append(cleaned)
        return seen


class ProductUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    aliases: Optional[list[str]] = None
    category: Optional[str] = Field(default=None, max_length=100)
    brand: Optional[str] = Field(default=None, max_length=100)
    unit: Optional[str] = Field(default=None, min_length=1, max_length=32)
    price: Optional[float] = Field(default=None, ge=0)
    bulk_rules: Optional[list[BulkRule]] = None
    stock_quantity: Optional[float] = Field(default=None, ge=0)
    low_stock_threshold: Optional[float] = Field(default=None, ge=0)
    is_active: Optional[bool] = None

    @field_validator("aliases")
    @classmethod
    def normalize_aliases(cls, v: Optional[list[str]]) -> Optional[list[str]]:
        if v is None:
            return None
        seen: list[str] = []
        for alias in v:
            cleaned = alias.strip().lower()
            if cleaned and cleaned not in seen:
                seen.append(cleaned)
        return seen


class StockAdjustRequest(BaseModel):
    quantity_changed: float = Field(..., description="Positive for restock, negative for deduction")
    operation_type: Literal["restock", "deduction", "adjustment", "reversal", "initial"]
    reason: str = Field(..., min_length=1, max_length=300)
    order_id: Optional[str] = None

    @field_validator("quantity_changed")
    @classmethod
    def non_zero_change(cls, v: float) -> float:
        if v == 0:
            raise ValueError("quantity_changed must be non-zero")
        return v

    @model_validator(mode="after")
    def validate_sign(self):
        if self.operation_type == "deduction" and self.quantity_changed > 0:
            raise ValueError("deduction operation requires a negative quantity_changed")
        if self.operation_type == "restock" and self.quantity_changed < 0:
            raise ValueError("restock operation requires a positive quantity_changed")
        return self


class CustomerCreate(BaseModel):
    customer_id: Optional[str] = Field(default=None, max_length=64)
    name: str = Field(..., min_length=1, max_length=150)
    phone: str = Field(..., min_length=5, max_length=32)
    customer_type: Literal["household", "wholesale"] = "household"
    preferred_brands: list[str] = Field(default_factory=list)
    credit_limit: float = Field(default=0, ge=0)
    current_credit_balance: float = Field(default=0, ge=0)
    purchase_history: list[dict[str, Any]] = Field(default_factory=list)

    @field_validator("name")
    @classmethod
    def strip_required_name(cls, v: str) -> str:
        return _require_non_empty(v, "name")

    @field_validator("phone")
    @classmethod
    def normalize_phone(cls, v: str) -> str:
        return validate_and_normalize_phone(v)


class CustomerCreditUpdateRequest(BaseModel):
    amount: float = Field(..., gt=0)
    transaction_type: Literal["credit", "payment"]
    payment_method: str = Field(default="credit", min_length=1, max_length=50)
    description: str = Field(..., min_length=1, max_length=300)
    order_id: Optional[str] = None
    allow_limit_override: bool = False


class OrderItemInput(BaseModel):
    sku: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=200)
    quantity: float = Field(..., gt=0)
    unit: str = Field(..., min_length=1, max_length=32)
    unit_price: float = Field(..., ge=0)
    bulk_applied: bool = False
    line_total: Optional[float] = Field(default=None, ge=0)

    @field_validator("sku")
    @classmethod
    def normalize_sku(cls, v: str) -> str:
        return _require_non_empty(v, "sku").upper()


class OrderCreate(BaseModel):
    store_id: str = Field(default="STORE-001", min_length=1, max_length=64)
    order_id: Optional[str] = Field(default=None, max_length=64)
    customer_id: str = Field(..., min_length=1, max_length=64)
    customer_name: str = Field(..., min_length=1, max_length=150)
    customer_phone: str = Field(..., min_length=5, max_length=32)

    @field_validator("customer_phone")
    @classmethod
    def normalize_customer_phone(cls, v: str) -> str:
        return validate_and_normalize_phone(v)
    items: list[OrderItemInput] = Field(..., min_length=1)
    subtotal: float = Field(..., ge=0)
    discount: float = Field(default=0, ge=0)
    total_amount: float = Field(..., ge=0)
    payment_method: Literal["cash", "credit", "online", "cod"] = "cash"
    payment_status: Literal["unpaid", "partial", "paid", "pending_approval"] = "unpaid"
    order_status: Literal[
        "new",
        "awaiting_confirmation",
        "needs_clarification",
        "pending_approval",
        "confirmed",
        "packed",
        "delivered",
        "cancelled",
    ] = "new"
    delivery_date: Optional[str] = None
    order_version: int = Field(default=1, ge=1)
    source: Literal["text", "voice", "image"] = "text"
    order_channel: Literal["app", "whatsapp"] = "app"
    risk_flags: list[str] = Field(default_factory=list)


class TransactionCreate(BaseModel):
    transaction_id: Optional[str] = Field(default=None, max_length=64)
    customer_id: str = Field(..., min_length=1, max_length=64)
    order_id: Optional[str] = Field(default=None, max_length=64)
    transaction_type: Literal["sale", "payment", "credit"]
    amount: float = Field(..., gt=0)
    payment_method: str = Field(default="cash", min_length=1, max_length=50)
    description: str = Field(..., min_length=1, max_length=300)


class OwnerApprovalCreate(BaseModel):
    store_id: str = Field(default="STORE-001", min_length=1, max_length=64)
    approval_id: Optional[str] = Field(default=None, max_length=64)
    order_id: Optional[str] = Field(default=None, max_length=64)
    customer_id: Optional[str] = Field(default=None, max_length=64)
    reason: str = Field(..., min_length=1, max_length=500)
    risk_type: str = Field(..., min_length=1, max_length=100)
    requested_amount: float = Field(default=0, ge=0)
    metadata: dict[str, Any] = Field(default_factory=dict)


class OwnerApprovalResolve(BaseModel):
    status: Literal["approved", "rejected"]
    owner_decision: str = Field(..., min_length=1, max_length=500)
    learned_phrase: Optional[str] = None
    corrected_sku: Optional[str] = None


class ProcessingLogCreate(BaseModel):
    store_id: str = Field(default="STORE-001", min_length=1, max_length=64)
    log_id: Optional[str] = Field(default=None, max_length=64)
    order_id: Optional[str] = Field(default=None, max_length=64)
    customer_id: Optional[str] = Field(default=None, max_length=64)
    input_type: Literal["text", "voice", "image"] = "text"
    processing_stage: str = Field(..., min_length=1, max_length=100)
    extracted_data: dict[str, Any] | list[Any] = Field(default_factory=dict)
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    risk_flags: list[str] = Field(default_factory=list)
    token_usage: dict[str, int] = Field(default_factory=dict)
    processing_time: float = Field(default=0.0, ge=0.0)
    status: Literal["success", "warning", "error"] = "success"
    error_message: Optional[str] = None


class OrderHistoryCreate(BaseModel):
    customer_id: str = Field(..., min_length=1, max_length=64)
    order_id: str = Field(..., min_length=1, max_length=64)
    items: list[dict[str, Any]] = Field(..., min_length=1)
    total_amount: float = Field(..., ge=0)
    purchase_date: Optional[datetime] = None
    preferred_products: list[str] = Field(default_factory=list)


class OTPRequest(BaseModel):
    phone: str = Field(..., min_length=5, max_length=32)
    name: Optional[str] = Field(default=None, max_length=150)
    customer_type: Literal["household", "wholesale"] = "household"
    simulate_no_whatsapp: bool = False

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, v: str) -> str:
        return validate_and_normalize_phone(v)


class OTPVerifyRequest(BaseModel):
    phone: str = Field(..., min_length=5, max_length=32)
    otp: str = Field(..., min_length=6, max_length=6)
    password: Optional[str] = Field(default=None, min_length=6, max_length=128)
    name: Optional[str] = Field(default=None, max_length=150)
    customer_type: Literal["household", "wholesale"] = "household"

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, v: str) -> str:
        return validate_and_normalize_phone(v)


class PasswordLoginRequest(BaseModel):
    phone: str = Field(..., min_length=5, max_length=32)
    password: str = Field(..., min_length=6, max_length=128)

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, v: str) -> str:
        return validate_and_normalize_phone(v)


class StoreInitialItem(BaseModel):
    sku: Optional[str] = Field(default=None, max_length=64)
    name: str = Field(..., min_length=1, max_length=200)
    aliases: list[str] = Field(default_factory=list)
    category: str = Field(default="General", max_length=100)
    brand: str = Field(default="Generic", max_length=100)
    unit: str = Field(..., min_length=1, max_length=32)
    price: float = Field(..., ge=0)
    stock_quantity: float = Field(..., ge=0)
    low_stock_threshold: float = Field(default=5, ge=0)
    bulk_rules: list[BulkRule] = Field(default_factory=list)

    @field_validator("name", "unit", "category", "brand")
    @classmethod
    def strip_item_text(cls, v: str, info) -> str:
        return _require_non_empty(v, info.field_name)


class StoreCreate(BaseModel):
    store_id: Optional[str] = Field(default=None, max_length=64)
    name: str = Field(..., min_length=1, max_length=150)
    location: str = Field(..., min_length=1, max_length=250)
    phone: str = Field(..., min_length=5, max_length=32)
    owner_phone: Optional[str] = Field(default=None, max_length=32)
    owner_user_id: Optional[str] = Field(default=None, max_length=64)
    description: str = Field(default="", max_length=400)
    initial_items: list[StoreInitialItem] = Field(default_factory=list)

    @field_validator("name", "location")
    @classmethod
    def strip_store_text(cls, v: str, info) -> str:
        return _require_non_empty(v, info.field_name)

    @field_validator("phone")
    @classmethod
    def validate_store_phone(cls, v: str) -> str:
        return validate_and_normalize_phone(v)

    @field_validator("owner_phone")
    @classmethod
    def validate_owner_phone(cls, v: Optional[str]) -> Optional[str]:
        if v is None or not v.strip():
            return None
        return validate_and_normalize_phone(v)
