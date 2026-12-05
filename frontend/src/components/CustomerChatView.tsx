import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  Linking,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from "react-native";
import {
  Customer,
  NotificationReceipt,
  Order,
  OwnerApproval,
  ProcessingLog,
  Product,
  StoreInfo,
  UserAccount,
  apiFetchJson,
  cardShadow,
  colors,
  validatePhoneInput,
} from "../theme";
import { PrimaryButton, SegmentedTabs, TypingDots } from "./CommonUI";
import { TraceDetailPanel } from "./TraceInspectorView";

type ChatTurn = {
  id: string;
  sender: "customer" | "bot";
  text: string;
  inputType?: string;
  attachmentName?: string;
  detectedLanguage?: string;
  order?: Order | null;
  whatsappConfirmation?: string | null;
  notificationReceipt?: NotificationReceipt | null;
  quickReplies?: string[];
  riskFlags?: string[];
  ownerApproval?: OwnerApproval | null;
  tokenUsage?: { prompt_tokens?: number; completion_tokens?: number; total_tokens?: number };
  processingMs?: number;
  traceLog?: ProcessingLog | null;
  isError?: boolean;
};

type CustomerSubTab = "order" | "my_orders";

const QUICK_SCENARIO_CHIPS = [
  "2 kg chawal, dedh dozen anday, aur wohi doodh jo pichli baar liya tha",
  "Same as last time",
  "Make the rice 5 kg and remove the eggs",
  "Deliver tomorrow instead",
  "500 kg cheeni bhej dein",
  "2 anday",
  "Kal wale anday kharab niklay thay",
];

export function CustomerChatView({
  apiUrl,
  loggedInUser,
  loggedInCustomer,
  refreshSignal,
  onStatusChange,
  onOrderActivity,
}: {
  apiUrl: string;
  loggedInUser: UserAccount;
  loggedInCustomer: Customer | null;
  refreshSignal: number;
  onStatusChange: (status: "online" | "offline") => void;
  onOrderActivity: () => void;
}) {
  const [subTab, setSubTab] = useState<CustomerSubTab>("order");

  // Stores & selected store catalog
  const [stores, setStores] = useState<StoreInfo[]>([]);
  const [selectedStoreId, setSelectedStoreId] = useState<string>("STORE-001");
  const [storeProducts, setStoreProducts] = useState<Product[]>([]);
  const [showCatalog, setShowCatalog] = useState(false);

  // Customer identity (pre-filled from OTP login)
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [phone, setPhone] = useState(loggedInUser.phone);
  const [customerName, setCustomerName] = useState(loggedInUser.name);
  const [customerType, setCustomerType] = useState<"household" | "wholesale">(
    loggedInCustomer?.customer_type || "household"
  );
  const [paymentMethod, setPaymentMethod] = useState<"cash" | "credit">("cash");
  const [sessionId, setSessionId] = useState(() => `sess-${loggedInUser.phone}-${Date.now()}`);

  // Composer & media
  const [message, setMessage] = useState("");
  const [attachedFile, setAttachedFile] = useState<{
    file: File | Blob;
    name: string;
    kind: "voice" | "image";
  } | null>(null);
  const [recording, setRecording] = useState(false);
  const mediaRecorderRef = useRef<any>(null);
  const audioChunksRef = useRef<Blob[]>([]);
  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const [expandedTraceTurnId, setExpandedTraceTurnId] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [focused, setFocused] = useState(false);

  // My Orders & Inbox
  const [myOrders, setMyOrders] = useState<Order[]>([]);
  const [myNotifications, setMyNotifications] = useState<NotificationReceipt[]>([]);

  const audioInputRef = useRef<any>(null);
  const imageInputRef = useRef<any>(null);

  const loadStoresAndCustomers = useCallback(async () => {
    try {
      const [storesRes, custRes] = await Promise.all([
        apiFetchJson<{ stores: StoreInfo[] }>(`${apiUrl}/api/v1/stores`),
        apiFetchJson<{ customers: Customer[] }>(`${apiUrl}/api/v1/customers`),
      ]);
      onStatusChange("online");
      const fetchedStores = storesRes.stores || [];
      setStores(fetchedStores);
      if (fetchedStores.length && !fetchedStores.some((s) => s.store_id === selectedStoreId)) {
        setSelectedStoreId(fetchedStores[0].store_id);
      }
      setCustomers(custRes.customers || []);
    } catch {
      // Keep UI usable while offline
    }
  }, [apiUrl, onStatusChange, selectedStoreId]);

  const loadSelectedStoreCatalog = useCallback(async () => {
    if (!selectedStoreId) return;
    try {
      const prodRes = await apiFetchJson<{ products: Product[] }>(
        `${apiUrl}/api/v1/products?store_id=${encodeURIComponent(selectedStoreId)}`
      );
      setStoreProducts(prodRes.products || []);
    } catch {
      setStoreProducts([]);
    }
  }, [apiUrl, selectedStoreId]);

  const loadMyOrdersAndMessages = useCallback(async () => {
    const check = validatePhoneInput(phone);
    if (!check.valid) return;
    try {
      const [ordRes, notifRes] = await Promise.all([
        apiFetchJson<{ orders: Order[] }>(
          `${apiUrl}/api/v1/orders?customer_phone=${encodeURIComponent(phone.trim())}&limit=50`
        ),
        apiFetchJson<{ notifications: NotificationReceipt[] }>(
          `${apiUrl}/api/v1/notifications?phone=${encodeURIComponent(phone.trim())}&limit=50`
        ),
      ]);
      setMyOrders(ordRes.orders || []);
      setMyNotifications(notifRes.notifications || []);
    } catch {
      // ignore
    }
  }, [apiUrl, phone]);

  useEffect(() => {
    loadStoresAndCustomers();
  }, [loadStoresAndCustomers, refreshSignal]);

  useEffect(() => {
    loadSelectedStoreCatalog();
  }, [loadSelectedStoreCatalog, refreshSignal]);

  useEffect(() => {
    if (subTab === "my_orders") {
      loadMyOrdersAndMessages();
    }
  }, [subTab, loadMyOrdersAndMessages, refreshSignal]);

  const resetChat = async () => {
    try {
      await apiFetchJson(`${apiUrl}/api/v1/agent/reset`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: sessionId }),
      });
    } catch {
      // ignore
    }
    setTurns([]);
    setAttachedFile(null);
    setSessionId(`sess-${phone.trim()}-${selectedStoreId}-${Date.now()}`);
  };

  const startOrStopRecording = async () => {
    if (Platform.OS !== "web" || typeof navigator === "undefined" || !navigator.mediaDevices) {
      return;
    }
    if (recording && mediaRecorderRef.current) {
      mediaRecorderRef.current.stop();
      setRecording(false);
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const recorder = new MediaRecorder(stream);
      audioChunksRef.current = [];
      recorder.ondataavailable = (e: any) => {
        if (e.data && e.data.size > 0) audioChunksRef.current.push(e.data);
      };
      recorder.onstop = () => {
        const blob = new Blob(audioChunksRef.current, { type: recorder.mimeType || "audio/webm" });
        setAttachedFile({
          file: blob,
          name: `voice-note-${Date.now()}.webm`,
          kind: "voice",
        });
        stream.getTracks().forEach((t) => t.stop());
      };
      mediaRecorderRef.current = recorder;
      recorder.start();
      setRecording(true);
    } catch (err) {
      setTurns((prev) => [
        ...prev,
        {
          id: `err-${Date.now()}`,
          sender: "bot",
          text: `Microphone access unavailable: ${err instanceof Error ? err.message : "blocked"}. You can upload an audio file instead.`,
          isError: true,
        },
      ]);
    }
  };

  const handleFileChange = (kind: "voice" | "image", event: any) => {
    const file = event?.target?.files?.[0];
    if (file) {
      setAttachedFile({ file, name: file.name, kind });
    }
    if (event?.target) event.target.value = "";
  };

  const openUrl = (url: string) => {
    if (Platform.OS === "web" && typeof window !== "undefined") {
      window.open(url, "_blank");
    } else {
      Linking.openURL(url);
    }
  };

  const sendTurn = async (overrideText?: string) => {
    const textToSend = (overrideText ?? message).trim();
    if (!textToSend && !attachedFile) return;

    const phoneCheck = validatePhoneInput(phone);
    if (!phoneCheck.valid) {
      setTurns((prev) => [
        ...prev,
        {
          id: `err-${Date.now()}`,
          sender: "bot",
          text: phoneCheck.error || "Invalid mobile number",
          isError: true,
        },
      ]);
      return;
    }
    if (loading) return;

    const currentAttachment = attachedFile;
    const inputType = currentAttachment ? currentAttachment.kind : "text";

    setTurns((prev) => [
      ...prev,
      {
        id: `u-${Date.now()}`,
        sender: "customer",
        text:
          textToSend ||
          `[${inputType === "voice" ? "Voice Note" : "Handwritten Photo"}: ${currentAttachment?.name}]`,
        inputType,
        attachmentName: currentAttachment?.name,
      },
    ]);
    if (!overrideText) setMessage("");
    setAttachedFile(null);
    setLoading(true);

    try {
      const form = new FormData();
      form.append("customer_phone", phone.trim());
      form.append("customer_name", customerName.trim() || "Walk-in Customer");
      form.append("customer_type", customerType);
      form.append("payment_method", paymentMethod);
      form.append("input_type", inputType);
      form.append("session_id", sessionId);
      form.append("store_id", selectedStoreId);
      if (textToSend) form.append("text", textToSend);
      if (currentAttachment) {
        form.append("file", currentAttachment.file as any, currentAttachment.name);
      }

      const res = await apiFetchJson<any>(`${apiUrl}/api/v1/agent/process`, {
        method: "POST",
        body: form,
      });

      onStatusChange("online");
      onOrderActivity();
      loadSelectedStoreCatalog();

      setTurns((prev) => [
        ...prev,
        {
          id: `b-${Date.now()}`,
          sender: "bot",
          text: res.reply,
          detectedLanguage: res.detected_language,
          order: res.order,
          whatsappConfirmation: res.whatsapp_confirmation,
          notificationReceipt: res.notification_receipt || null,
          quickReplies: res.quick_replies || [],
          riskFlags: res.risk_flags || [],
          ownerApproval: res.owner_approval || null,
          tokenUsage: res.token_usage,
          processingMs: res.processing_time_ms,
          traceLog: res.trace_log || null,
        },
      ]);
    } catch (err) {
      onStatusChange("offline");
      setTurns((prev) => [
        ...prev,
        {
          id: `err-${Date.now()}`,
          sender: "bot",
          text: err instanceof Error ? err.message : "Could not reach backend",
          isError: true,
        },
      ]);
    } finally {
      setLoading(false);
    }
  };

  const selectedStore = stores.find((s) => s.store_id === selectedStoreId);

  return (
    <View>
      {/* Customer Sub-tabs */}
      <View style={styles.card}>
        <SegmentedTabs
          value={subTab}
          onChange={setSubTab}
          options={[
            { key: "order", label: "Browse Stores & Order" },
            { key: "my_orders", label: "My Orders & Inbox" },
          ]}
        />
      </View>

      {subTab === "my_orders" ? (
        <View>
          <View style={styles.card}>
            <View style={styles.cardHeader}>
              <Text style={styles.label}>My Orders ({phone})</Text>
              <Pressable onPress={loadMyOrdersAndMessages} style={styles.smallGhostBtn}>
                <Text style={styles.smallGhostText}>Refresh</Text>
              </Pressable>
            </View>
            {myOrders.length === 0 ? (
              <Text style={styles.emptyText}>No orders found for {phone} yet.</Text>
            ) : (
              myOrders.map((ord) => (
                <View key={ord.order_id} style={styles.orderCard}>
                  <View style={styles.cardHeader}>
                    <Text style={styles.orderTitle}>
                      {ord.order_id} (v{ord.order_version}) · {ord.store_id || "STORE-001"}
                    </Text>
                    <Text style={styles.orderTotal}>Rs {ord.total_amount}</Text>
                  </View>
                  <Text style={styles.subText}>
                    Channel: {(ord.order_channel || "app").toUpperCase()} · Status:{" "}
                    {ord.order_status.toUpperCase()} · Payment: {ord.payment_method.toUpperCase()}
                  </Text>
                  {ord.items.map((it, idx) => (
                    <Text key={idx} style={styles.lineText}>
                      • {it.name}: {it.quantity} {it.unit} = Rs {it.line_total}
                    </Text>
                  ))}
                  {ord.last_diff && ord.last_diff.length > 0 && (
                    <View style={styles.diffBox}>
                      <Text style={styles.diffTitle}>Updated Changes:</Text>
                      {ord.last_diff.map((d, i) => (
                        <Text key={i} style={styles.diffText}>
                          • [{d.type}] {d.detail}
                        </Text>
                      ))}
                    </View>
                  )}
                  <View style={styles.pdfRow}>
                    <Pressable
                      onPress={() => openUrl(`${apiUrl}/api/v1/orders/${ord.order_id}/invoice.pdf?lang=en`)}
                      style={styles.pdfBtn}
                    >
                      <Text style={styles.pdfBtnText}>PDF Invoice (EN)</Text>
                    </Pressable>
                    <Pressable
                      onPress={() => openUrl(`${apiUrl}/api/v1/orders/${ord.order_id}/invoice.pdf?lang=ur`)}
                      style={styles.pdfBtn}
                    >
                      <Text style={styles.pdfBtnText}>PDF Invoice (Urdu)</Text>
                    </Pressable>
                  </View>
                </View>
              ))
            )}
          </View>

          <View style={styles.card}>
            <Text style={[styles.label, { marginBottom: 8 }]}>
              WhatsApp / SMS Messages Sent to {phone}
            </Text>
            {myNotifications.length === 0 ? (
              <Text style={styles.emptyText}>No messages dispatched to this number yet.</Text>
            ) : (
              myNotifications.map((msg) => (
                <View key={msg.notification_id} style={styles.orderCard}>
                  <View style={styles.cardHeader}>
                    <Text style={styles.turnSender}>
                      {msg.channel.toUpperCase()} · {msg.message_type} ({msg.provider})
                    </Text>
                    <Text style={styles.turnMeta}>{msg.status}</Text>
                  </View>
                  <Text style={styles.turnText} selectable>
                    {msg.body}
                  </Text>
                </View>
              ))
            )}
          </View>
        </View>
      ) : (
        <View>
          {/* Store Browser Card */}
          <View style={styles.card}>
            <View style={styles.cardHeader}>
              <Text style={styles.label}>Select a Store ({stores.length} available)</Text>
              <Pressable onPress={() => setShowCatalog((v) => !v)} style={styles.smallGhostBtn}>
                <Text style={styles.smallGhostText}>
                  {showCatalog ? "Hide Stock" : `View Stock (${storeProducts.length})`}
                </Text>
              </Pressable>
            </View>

            <ScrollView
              horizontal
              showsHorizontalScrollIndicator={false}
              contentContainerStyle={styles.chipsRow}
            >
              {stores.map((st) => {
                const active = st.store_id === selectedStoreId;
                return (
                  <Pressable
                    key={st.store_id}
                    onPress={() => {
                      setSelectedStoreId(st.store_id);
                      setTurns([]);
                      setSessionId(`sess-${phone.trim()}-${st.store_id}-${Date.now()}`);
                    }}
                    style={[styles.storeCardChip, active && styles.storeCardChipActive]}
                  >
                    <Text style={[styles.storeName, active && { color: colors.accentText }]}>
                      {st.name}
                    </Text>
                    <Text style={[styles.storeMeta, active && { color: colors.accentText }]}>
                      {st.location} · {st.in_stock_count ?? 0}/{st.product_count ?? 0} in stock
                    </Text>
                  </Pressable>
                );
              })}
            </ScrollView>

            {selectedStore && (
              <Text style={styles.subText}>
                Ordering from <Text style={{ color: colors.accent }}>{selectedStore.name}</Text> ({selectedStore.location} · {selectedStore.phone})
              </Text>
            )}

            {showCatalog && (
              <View style={styles.catalogList}>
                {storeProducts.map((p) => (
                  <View key={p.sku} style={styles.catalogRow}>
                    <Text style={styles.catalogName}>
                      {p.name} ({p.sku})
                    </Text>
                    <Text style={styles.catalogMeta}>
                      Rs {p.price}/{p.unit} · Stock: {p.stock_quantity} {p.unit}
                    </Text>
                  </View>
                ))}
              </View>
            )}
          </View>

          {/* Customer Profile & Mode Card */}
          <View style={styles.card}>
            <View style={styles.cardHeader}>
              <Text style={styles.label}>Ordering As</Text>
              <Pressable onPress={resetChat} style={styles.smallGhostBtn}>
                <Text style={styles.smallGhostText}>New Chat</Text>
              </Pressable>
            </View>

            <ScrollView
              horizontal
              showsHorizontalScrollIndicator={false}
              contentContainerStyle={styles.chipsRow}
            >
              <Pressable
                onPress={() => {
                  setPhone(loggedInUser.phone);
                  setCustomerName(loggedInUser.name);
                  setCustomerType(loggedInCustomer?.customer_type || "household");
                }}
                style={[styles.chip, phone === loggedInUser.phone && styles.chipActive]}
              >
                <Text style={[styles.chipText, phone === loggedInUser.phone && styles.chipTextActive]}>
                  My Account ({loggedInUser.phone})
                </Text>
              </Pressable>
              {customers
                .filter((c) => c.phone !== loggedInUser.phone)
                .map((c) => {
                  const active = phone === c.phone;
                  return (
                    <Pressable
                      key={c.customer_id}
                      onPress={() => {
                        setPhone(c.phone);
                        setCustomerName(c.name);
                        setCustomerType(c.customer_type);
                      }}
                      style={[styles.chip, active && styles.chipActive]}
                    >
                      <Text style={[styles.chipText, active && styles.chipTextActive]}>
                        {c.name} ({c.phone})
                      </Text>
                    </Pressable>
                  );
                })}
            </ScrollView>

            <View style={styles.rowGap}>
              <View style={styles.halfCol}>
                <Text style={styles.fieldLabel}>Customer Phone</Text>
                <TextInput
                  style={styles.miniInput}
                  value={phone}
                  onChangeText={setPhone}
                  placeholder="+92-300-..."
                  placeholderTextColor={colors.textMuted}
                />
              </View>
              <View style={styles.halfCol}>
                <Text style={styles.fieldLabel}>Name</Text>
                <TextInput
                  style={styles.miniInput}
                  value={customerName}
                  onChangeText={setCustomerName}
                  placeholder="Customer name"
                  placeholderTextColor={colors.textMuted}
                />
              </View>
            </View>

            <View style={[styles.rowGap, { marginTop: 10 }]}>
              <View style={styles.halfCol}>
                <Text style={styles.fieldLabel}>Account Type</Text>
                <View style={styles.pillRow}>
                  {(["household", "wholesale"] as const).map((t) => (
                    <Pressable
                      key={t}
                      onPress={() => setCustomerType(t)}
                      style={[styles.miniPill, customerType === t && styles.miniPillActive]}
                    >
                      <Text
                        style={[
                          styles.miniPillText,
                          customerType === t && styles.miniPillTextActive,
                        ]}
                      >
                        {t === "household" ? "Household" : "Wholesale"}
                      </Text>
                    </Pressable>
                  ))}
                </View>
              </View>

              <View style={styles.halfCol}>
                <Text style={styles.fieldLabel}>Payment</Text>
                <View style={styles.pillRow}>
                  {(["cash", "credit"] as const).map((pm) => (
                    <Pressable
                      key={pm}
                      onPress={() => setPaymentMethod(pm)}
                      style={[styles.miniPill, paymentMethod === pm && styles.miniPillActive]}
                    >
                      <Text
                        style={[
                          styles.miniPillText,
                          paymentMethod === pm && styles.miniPillTextActive,
                        ]}
                      >
                        {pm === "cash" ? "Cash" : "Credit"}
                      </Text>
                    </Pressable>
                  ))}
                </View>
              </View>
            </View>
          </View>

          {/* Conversation Thread */}
          {turns.length > 0 && (
            <View style={styles.card}>
              <Text style={[styles.label, { marginBottom: 10 }]}>WhatsApp Order Thread</Text>
              {turns.map((turn) => (
                <View
                  key={turn.id}
                  style={[
                    styles.turnBox,
                    turn.sender === "customer" ? styles.userTurn : styles.botTurn,
                    turn.isError && styles.errorTurn,
                  ]}
                >
                  <View style={styles.turnHeader}>
                    <Text style={styles.turnSender}>
                      {turn.sender === "customer" ? "Customer" : "Kiryana AI"}
                      {turn.inputType && turn.inputType !== "text"
                        ? ` · ${turn.inputType.toUpperCase()}`
                        : ""}
                      {turn.detectedLanguage ? ` · ${turn.detectedLanguage}` : ""}
                    </Text>
                    {turn.processingMs !== undefined && (
                      <Text style={styles.turnMeta}>
                        {Math.round(turn.processingMs)} ms · {turn.tokenUsage?.total_tokens ?? 0} tok
                      </Text>
                    )}
                  </View>

                  <Text style={styles.turnText} selectable>
                    {turn.text}
                  </Text>

                  {turn.riskFlags && turn.riskFlags.length > 0 && (
                    <View style={styles.badgeWrap}>
                      {turn.riskFlags.map((flag) => (
                        <View key={flag} style={styles.warnBadge}>
                          <Text style={styles.warnBadgeText}>FLAG: {flag}</Text>
                        </View>
                      ))}
                    </View>
                  )}

                  {turn.traceLog && (
                    <View style={{ marginTop: 8 }}>
                      <Pressable
                        onPress={() =>
                          setExpandedTraceTurnId(
                            expandedTraceTurnId === turn.id ? null : turn.id
                          )
                        }
                        style={styles.smallGhostBtn}
                      >
                        <Text style={styles.smallGhostText}>
                          {expandedTraceTurnId === turn.id
                            ? "▲ Hide AI Trace & Tokens"
                            : `▼ Inspect AI Trace (${turn.tokenUsage?.total_tokens ?? 0} tok · ${turn.traceLog.extracted_data?.pipeline_steps?.length ?? 0} steps)`}
                        </Text>
                      </Pressable>
                      {expandedTraceTurnId === turn.id && (
                        <TraceDetailPanel log={turn.traceLog} />
                      )}
                    </View>
                  )}

                  {turn.quickReplies && turn.quickReplies.length > 0 && (
                    <View style={styles.quickReplyRow}>
                      {turn.quickReplies.map((qr) => (
                        <Pressable
                          key={qr}
                          disabled={loading}
                          onPress={() => sendTurn(qr)}
                          style={styles.quickReplyBtn}
                        >
                          <Text style={styles.quickReplyText}>{qr}</Text>
                        </Pressable>
                      ))}
                    </View>
                  )}

                  {turn.order && (
                    <View style={styles.orderSummaryBox}>
                      <View style={styles.cardHeader}>
                        <Text style={styles.orderTitle}>
                          {turn.order.order_id} (v{turn.order.order_version}) ·{" "}
                          {turn.order.order_status.toUpperCase()} ·{" "}
                          {(turn.order.order_channel || "app").toUpperCase()}
                        </Text>
                        <Text style={styles.orderTotal}>Rs {turn.order.total_amount}</Text>
                      </View>

                      {turn.notificationReceipt && (
                        <View style={styles.notifBadge}>
                          <Text style={styles.notifBadgeText}>
                            ✓ WhatsApp message sent to {turn.notificationReceipt.recipient_phone} (
                            {turn.notificationReceipt.message_type} · {turn.notificationReceipt.status})
                          </Text>
                        </View>
                      )}

                      {turn.order.last_diff && turn.order.last_diff.length > 0 && (
                        <View style={styles.diffBox}>
                          <Text style={styles.diffTitle}>
                            Highlighted v{turn.order.order_version} Diff:
                          </Text>
                          {turn.order.last_diff.map((d, idx) => (
                            <Text key={idx} style={styles.diffText}>
                              • [{d.type}] {d.detail}
                            </Text>
                          ))}
                        </View>
                      )}

                      {turn.whatsappConfirmation && (
                        <View style={styles.waBox}>
                          <Text style={styles.waTitle}>WhatsApp Confirmation:</Text>
                          <Text style={styles.waBody} selectable>
                            {turn.whatsappConfirmation}
                          </Text>
                        </View>
                      )}

                      <View style={styles.pdfRow}>
                        <Pressable
                          onPress={() =>
                            openUrl(
                              `${apiUrl}/api/v1/orders/${turn.order!.order_id}/invoice.pdf?lang=en`
                            )
                          }
                          style={styles.pdfBtn}
                        >
                          <Text style={styles.pdfBtnText}>PDF Invoice (EN)</Text>
                        </Pressable>
                        <Pressable
                          onPress={() =>
                            openUrl(
                              `${apiUrl}/api/v1/orders/${turn.order!.order_id}/invoice.pdf?lang=ur`
                            )
                          }
                          style={styles.pdfBtn}
                        >
                          <Text style={styles.pdfBtnText}>PDF Invoice (Urdu)</Text>
                        </Pressable>
                      </View>
                    </View>
                  )}
                </View>
              ))}
            </View>
          )}

          {/* Multi-input Composer */}
          <View style={styles.card}>
            <View style={styles.cardHeader}>
              <Text style={styles.label}>Send Order (Text / Voice / Photo)</Text>
              {message.length > 0 && !loading && (
                <Pressable onPress={() => setMessage("")} hitSlop={10}>
                  <Text style={styles.clearText}>Clear</Text>
                </Pressable>
              )}
            </View>

            <TextInput
              style={[styles.input, focused && styles.inputFocused]}
              placeholder="Type Urdu, Roman Urdu, English, or attach a voice note / handwritten photo..."
              placeholderTextColor={colors.textMuted}
              value={message}
              onChangeText={setMessage}
              onFocus={() => setFocused(true)}
              onBlur={() => setFocused(false)}
              maxLength={1000}
              editable={!loading}
              multiline
            />
            <Text style={styles.counter}>{message.length}/1000</Text>

            {Platform.OS === "web" && (
              <View style={{ display: "none" } as any}>
                <input
                  ref={audioInputRef}
                  type="file"
                  accept="audio/*"
                  onChange={(e) => handleFileChange("voice", e)}
                />
                <input
                  ref={imageInputRef}
                  type="file"
                  accept="image/*"
                  onChange={(e) => handleFileChange("image", e)}
                />
              </View>
            )}

            <View style={styles.mediaRow}>
              {Platform.OS === "web" && (
                <>
                  <Pressable
                    onPress={startOrStopRecording}
                    disabled={loading}
                    style={[styles.mediaBtn, recording && styles.mediaBtnRecording]}
                  >
                    <Text style={[styles.mediaBtnText, recording && { color: colors.danger }]}>
                      {recording ? "■ Stop Voice" : "● Record Voice"}
                    </Text>
                  </Pressable>
                  <Pressable
                    onPress={() => audioInputRef.current?.click()}
                    disabled={loading}
                    style={styles.mediaBtn}
                  >
                    <Text style={styles.mediaBtnText}>Upload Audio</Text>
                  </Pressable>
                  <Pressable
                    onPress={() => imageInputRef.current?.click()}
                    disabled={loading}
                    style={styles.mediaBtn}
                  >
                    <Text style={styles.mediaBtnText}>List Photo</Text>
                  </Pressable>
                </>
              )}
            </View>

            {attachedFile && (
              <View style={styles.attachedPill}>
                <Text style={styles.attachedText} numberOfLines={1}>
                  Attached ({attachedFile.kind}): {attachedFile.name}
                </Text>
                <Pressable onPress={() => setAttachedFile(null)}>
                  <Text style={styles.removeAttach}>Remove</Text>
                </Pressable>
              </View>
            )}

            <ScrollView
              horizontal
              showsHorizontalScrollIndicator={false}
              contentContainerStyle={styles.chipsRow}
            >
              {QUICK_SCENARIO_CHIPS.map((prompt) => (
                <Pressable
                  key={prompt}
                  disabled={loading}
                  onPress={() => setMessage(prompt)}
                  style={styles.chip}
                >
                  <Text style={styles.chipText}>{prompt}</Text>
                </Pressable>
              ))}
            </ScrollView>

            <PrimaryButton
              label="Send to Store Agent"
              loadingLabel="Processing with Gemini & Store Rules..."
              loading={loading}
              disabled={(!message.trim() && !attachedFile) || loading}
              onPress={() => sendTurn()}
            />
          </View>

          {loading && (
            <View style={styles.waitingBox}>
              <TypingDots />
              <Text style={styles.waitingText}>
                Running transcription/OCR, customer memory, stock check & guardrails...
              </Text>
            </View>
          )}
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    backgroundColor: colors.surface,
    borderRadius: 18,
    borderWidth: 1,
    borderColor: colors.border,
    padding: 16,
    marginBottom: 16,
    ...cardShadow,
  },
  cardHeader: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    marginBottom: 10,
  },
  label: {
    fontSize: 15,
    fontWeight: "700",
    color: colors.text,
  },
  subText: {
    fontSize: 12,
    color: colors.textMuted,
    marginTop: 4,
  },
  emptyText: {
    fontSize: 13,
    color: colors.textMuted,
    paddingVertical: 10,
  },
  smallGhostBtn: {
    backgroundColor: colors.surfaceAlt,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 8,
    paddingHorizontal: 10,
    paddingVertical: 5,
  },
  smallGhostText: {
    fontSize: 12,
    fontWeight: "600",
    color: colors.accent,
  },
  storeCardChip: {
    backgroundColor: colors.bg,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 12,
    paddingHorizontal: 12,
    paddingVertical: 9,
    marginRight: 8,
  },
  storeCardChipActive: {
    backgroundColor: colors.accent,
    borderColor: colors.accent,
  },
  storeName: {
    fontSize: 13,
    fontWeight: "800",
    color: colors.text,
  },
  storeMeta: {
    fontSize: 11,
    color: colors.textMuted,
    marginTop: 2,
  },
  catalogList: {
    marginTop: 10,
    backgroundColor: colors.bg,
    borderRadius: 10,
    padding: 10,
    borderWidth: 1,
    borderColor: colors.border,
  },
  catalogRow: {
    flexDirection: "row",
    justifyContent: "space-between",
    paddingVertical: 5,
    borderBottomWidth: 1,
    borderBottomColor: colors.surface,
  },
  catalogName: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.text,
    flex: 1,
  },
  catalogMeta: {
    fontSize: 12,
    color: colors.accent,
    fontWeight: "600",
  },
  orderCard: {
    backgroundColor: colors.bg,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 12,
    padding: 12,
    marginBottom: 10,
  },
  lineText: {
    fontSize: 12,
    color: colors.text,
    marginTop: 3,
  },
  rowGap: {
    flexDirection: "row",
    gap: 10,
  },
  halfCol: {
    flex: 1,
  },
  fieldLabel: {
    fontSize: 11,
    fontWeight: "600",
    color: colors.textMuted,
    marginBottom: 4,
  },
  miniInput: {
    backgroundColor: colors.bg,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 10,
    paddingHorizontal: 10,
    paddingVertical: 8,
    color: colors.text,
    fontSize: 13,
  },
  pillRow: {
    flexDirection: "row",
    gap: 6,
  },
  miniPill: {
    flex: 1,
    backgroundColor: colors.bg,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 10,
    paddingVertical: 8,
    alignItems: "center",
  },
  miniPillActive: {
    backgroundColor: colors.accentDark,
    borderColor: colors.accent,
  },
  miniPillText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textMuted,
  },
  miniPillTextActive: {
    color: colors.text,
  },
  chipsRow: {
    paddingVertical: 8,
    gap: 8,
  },
  chip: {
    backgroundColor: colors.surfaceAlt,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 999,
    paddingHorizontal: 12,
    paddingVertical: 7,
    marginRight: 8,
  },
  chipActive: {
    backgroundColor: colors.accent,
    borderColor: colors.accent,
  },
  chipText: {
    fontSize: 12,
    color: colors.text,
  },
  chipTextActive: {
    color: colors.accentText,
    fontWeight: "700",
  },
  input: {
    backgroundColor: colors.bg,
    borderWidth: 1.5,
    borderColor: colors.border,
    borderRadius: 12,
    padding: 14,
    minHeight: 88,
    maxHeight: 180,
    fontSize: 15,
    color: colors.text,
    textAlignVertical: "top",
  },
  inputFocused: {
    borderColor: colors.accent,
  },
  counter: {
    alignSelf: "flex-end",
    marginTop: 4,
    fontSize: 11,
    color: colors.textMuted,
  },
  clearText: {
    fontSize: 13,
    fontWeight: "600",
    color: colors.accent,
  },
  mediaRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 8,
    marginTop: 6,
    marginBottom: 6,
  },
  mediaBtn: {
    backgroundColor: colors.surfaceAlt,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 10,
    paddingHorizontal: 12,
    paddingVertical: 8,
  },
  mediaBtnRecording: {
    borderColor: colors.danger,
    backgroundColor: colors.dangerBg,
  },
  mediaBtnText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.text,
  },
  attachedPill: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    backgroundColor: colors.successBg,
    borderWidth: 1,
    borderColor: colors.accentDark,
    borderRadius: 10,
    paddingHorizontal: 12,
    paddingVertical: 8,
    marginTop: 4,
  },
  attachedText: {
    fontSize: 12,
    color: colors.success,
    flex: 1,
    marginRight: 8,
  },
  removeAttach: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.danger,
  },
  turnBox: {
    borderRadius: 14,
    padding: 12,
    marginBottom: 10,
    borderWidth: 1,
  },
  userTurn: {
    backgroundColor: colors.surfaceAlt,
    borderColor: colors.border,
  },
  botTurn: {
    backgroundColor: colors.bg,
    borderColor: colors.accentDark,
  },
  errorTurn: {
    backgroundColor: colors.dangerBg,
    borderColor: colors.danger,
  },
  turnHeader: {
    flexDirection: "row",
    justifyContent: "space-between",
    marginBottom: 6,
  },
  turnSender: {
    fontSize: 11,
    fontWeight: "700",
    color: colors.accent,
  },
  turnMeta: {
    fontSize: 11,
    color: colors.textMuted,
  },
  turnText: {
    fontSize: 14,
    lineHeight: 20,
    color: colors.text,
  },
  badgeWrap: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 6,
    marginTop: 8,
  },
  warnBadge: {
    backgroundColor: colors.warningBg,
    borderWidth: 1,
    borderColor: colors.warning,
    borderRadius: 6,
    paddingHorizontal: 8,
    paddingVertical: 3,
  },
  warnBadgeText: {
    fontSize: 11,
    fontWeight: "700",
    color: colors.warning,
  },
  quickReplyRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 8,
    marginTop: 10,
  },
  quickReplyBtn: {
    backgroundColor: colors.accent,
    borderRadius: 999,
    paddingHorizontal: 12,
    paddingVertical: 7,
  },
  quickReplyText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.accentText,
  },
  orderSummaryBox: {
    marginTop: 10,
    paddingTop: 10,
    borderTopWidth: 1,
    borderTopColor: colors.border,
  },
  orderTitle: {
    fontSize: 13,
    fontWeight: "700",
    color: colors.success,
  },
  orderTotal: {
    fontSize: 14,
    fontWeight: "800",
    color: colors.accent,
  },
  notifBadge: {
    backgroundColor: colors.successBg,
    borderWidth: 1,
    borderColor: colors.accentDark,
    borderRadius: 8,
    paddingHorizontal: 10,
    paddingVertical: 6,
    marginBottom: 8,
  },
  notifBadgeText: {
    fontSize: 11,
    fontWeight: "700",
    color: colors.success,
  },
  diffBox: {
    backgroundColor: colors.warningBg,
    borderWidth: 1,
    borderColor: colors.warning,
    borderRadius: 10,
    padding: 8,
    marginVertical: 8,
  },
  diffTitle: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.warning,
    marginBottom: 4,
  },
  diffText: {
    fontSize: 12,
    color: colors.text,
  },
  waBox: {
    backgroundColor: colors.surface,
    borderRadius: 10,
    padding: 10,
    marginBottom: 8,
  },
  waTitle: {
    fontSize: 11,
    fontWeight: "700",
    color: colors.textMuted,
    marginBottom: 4,
  },
  waBody: {
    fontSize: 12,
    lineHeight: 18,
    color: colors.text,
  },
  pdfRow: {
    flexDirection: "row",
    gap: 8,
    marginTop: 8,
  },
  pdfBtn: {
    flex: 1,
    backgroundColor: colors.surfaceAlt,
    borderWidth: 1,
    borderColor: colors.accent,
    borderRadius: 10,
    paddingVertical: 8,
    alignItems: "center",
  },
  pdfBtnText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.accent,
  },
  waitingBox: {
    alignItems: "center",
    paddingVertical: 16,
  },
  waitingText: {
    marginTop: 10,
    fontSize: 12,
    color: colors.textMuted,
    textAlign: "center",
  },
});
