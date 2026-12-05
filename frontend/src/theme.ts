import { Platform } from "react-native";

export const LOCAL_API_URL = "http://127.0.0.1:8000";
export const CLOUD_API_URL = "https://combits-hacksphere-2026.onrender.com";
export const REQUEST_TIMEOUT_MS = 60000;

export const colors = {
  bg: "#0B1B2B",
  surface: "#112A40",
  surfaceAlt: "#16344F",
  border: "#23496B",
  text: "#EAF4FB",
  textMuted: "#8FA9BF",
  accent: "#2DD4BF",
  accentDark: "#0F766E",
  accentText: "#042F2E",
  danger: "#F87171",
  dangerBg: "#3A1F27",
  success: "#34D399",
  successBg: "#11332B",
  warning: "#FBBF24",
  warningBg: "#3B2D14",
};

export const cardShadow = Platform.select({
  ios: {
    shadowColor: "#000",
    shadowOffset: { width: 0, height: 8 },
    shadowOpacity: 0.25,
    shadowRadius: 16,
  },
  android: { elevation: 6 },
  default: {},
});

export type Backend = "local" | "cloud";
export type Status = "idle" | "online" | "offline";

export type UserAccount = {
  user_id: string;
  phone: string;
  name: string;
  is_verified: boolean;
};

export type StoreInfo = {
  store_id: string;
  name: string;
  location: string;
  phone: string;
  owner_phone?: string;
  description?: string;
  product_count?: number;
  in_stock_count?: number;
};

export type NotificationReceipt = {
  notification_id: string;
  recipient_phone: string;
  channel: string;
  provider: string;
  message_type: string;
  order_id?: string | null;
  store_id?: string | null;
  body: string;
  status: string;
  created_at: string;
};

export type Product = {
  store_id?: string;
  sku: string;
  name: string;
  aliases: string[];
  category: string;
  brand: string;
  unit: string;
  price: number;
  bulk_rules: { min_quantity: number; unit_price: number; description?: string }[];
  stock_quantity: number;
  low_stock_threshold: number;
  is_active: boolean;
  is_low_stock?: boolean;
  is_out_of_stock?: boolean;
};

export type Customer = {
  customer_id: string;
  name: string;
  phone: string;
  customer_type: "household" | "wholesale";
  preferred_brands: string[];
  credit_limit: number;
  current_credit_balance: number;
};

export type OrderItem = {
  sku: string;
  name: string;
  quantity: number;
  unit: string;
  unit_price: number;
  bulk_applied?: boolean;
  line_total: number;
};

export type Order = {
  store_id?: string;
  order_id: string;
  customer_id: string;
  customer_name: string;
  customer_phone: string;
  items: OrderItem[];
  subtotal: number;
  discount: number;
  total_amount: number;
  payment_method: string;
  payment_status: string;
  order_status: string;
  delivery_date?: string | null;
  order_version: number;
  source: string;
  order_channel?: "app" | "whatsapp";
  risk_flags: string[];
  last_diff?: { type: string; sku?: string | null; detail: string }[];
  created_at: string;
  updated_at: string;
};

export type WhatsAppInboxMessage = {
  message_id: string;
  store_id: string;
  store_phone?: string | null;
  from_phone: string;
  sender_name: string;
  input_type: string;
  body: string;
  media_filename?: string | null;
  processing_status: string;
  order_id?: string | null;
  bot_reply?: string | null;
  reply_delivery_status?: string | null;
  reply_delivery_provider?: string | null;
  reply_notification_id?: string | null;
  reply_delivery_description?: string | null;
  created_at: string;
};

export type OwnerApproval = {
  store_id?: string;
  approval_id: string;
  order_id?: string | null;
  customer_id?: string | null;
  reason: string;
  risk_type: string;
  requested_amount: number;
  status: "pending" | "approved" | "rejected";
  owner_decision?: string | null;
  metadata?: Record<string, any>;
  created_at: string;
  resolved_at?: string | null;
};

export type ProcessingLog = {
  store_id?: string;
  log_id: string;
  order_id?: string | null;
  customer_id?: string | null;
  input_type: string;
  processing_stage: string;
  extracted_data: Record<string, any>;
  confidence: number;
  risk_flags: string[];
  token_usage: { prompt_tokens?: number; completion_tokens?: number; total_tokens?: number };
  processing_time: number;
  status: string;
  error_message?: string | null;
  created_at: string;
};

export type DashboardSummary = {
  store_id?: string | null;
  total_orders: number;
  status_counts: Record<string, number>;
  total_sales_revenue: number;
  low_stock_count: number;
  out_of_stock_count: number;
  pending_approvals_count: number;
  total_outstanding_credit: number;
};

export type TraceSummary = {
  store_id?: string | null;
  total_runs: number;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  avg_processing_ms: number;
  by_input_type: Record<string, number>;
  by_status: Record<string, number>;
  risk_flag_counts: Record<string, number>;
};

export function validatePhoneInput(raw: string): { valid: boolean; error?: string } {
  const trimmed = raw.trim();
  if (!trimmed) return { valid: false, error: "Mobile number is required" };
  if (/[a-zA-Z]/.test(trimmed)) {
    return { valid: false, error: "Mobile number cannot contain letters" };
  }
  const compact = trimmed.replace(/[\s\-()]+/g, "").replace(/^00/, "+");
  if (/^03\d{9}$/.test(compact) || /^923\d{9}$/.test(compact) || /^\+923\d{9}$/.test(compact)) {
    return { valid: true };
  }
  if (/^\+[1-9]\d{9,14}$/.test(compact) && !compact.startsWith("+92")) {
    return { valid: true };
  }
  return {
    valid: false,
    error: "Enter a valid mobile number (e.g. 03005550192 or +92-300-5550192)",
  };
}

export async function apiFetchJson<T = any>(
  url: string,
  options: RequestInit = {},
  timeoutMs: number = REQUEST_TIMEOUT_MS
): Promise<T> {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const res = await fetch(url, { ...options, signal: controller.signal });
    let data: any = null;
    try {
      data = await res.json();
    } catch {
      data = null;
    }
    if (!res.ok) {
      const detail =
        typeof data?.detail === "string"
          ? data.detail
          : Array.isArray(data?.detail)
          ? data.detail.map((d: any) => d.msg).join("; ")
          : null;
      throw new Error(detail || `Request failed (HTTP ${res.status})`);
    }
    return data as T;
  } catch (err) {
    if (err instanceof Error && err.name === "AbortError") {
      throw new Error(
        `No reply after ${timeoutMs / 1000}s. The server may still be waking up, please try again.`
      );
    }
    throw err;
  } finally {
    clearTimeout(timeoutId);
  }
}
