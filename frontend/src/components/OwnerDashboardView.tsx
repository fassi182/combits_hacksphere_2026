import React, { useCallback, useEffect, useState } from "react";
import {
  ActivityIndicator,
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
  DashboardSummary,
  NotificationReceipt,
  Order,
  OwnerApproval,
  ProcessingLog,
  Product,
  StoreInfo,
  WhatsAppInboxMessage,
  apiFetchJson,
  cardShadow,
  colors,
  validatePhoneInput,
} from "../theme";
import { SegmentedTabs } from "./CommonUI";

type OwnerTab = "orders" | "wa_inbox" | "decisions" | "stock" | "trace";

const ORDER_FILTERS = [
  "all",
  "awaiting_confirmation",
  "new",
  "needs_clarification",
  "pending_approval",
  "confirmed",
  "packed",
  "delivered",
];

export function OwnerDashboardView({
  apiUrl,
  selectedStoreId,
  onSelectStoreId,
  onAddStorePress,
  refreshSignal,
  onStatusChange,
}: {
  apiUrl: string;
  selectedStoreId: string;
  onSelectStoreId: (storeId: string) => void;
  onAddStorePress: () => void;
  refreshSignal: number;
  onStatusChange: (status: "online" | "offline") => void;
}) {
  const [tab, setTab] = useState<OwnerTab>("orders");
  const [loading, setLoading] = useState(false);
  const [actionMsg, setActionMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [stores, setStores] = useState<StoreInfo[]>([]);
  const [summary, setSummary] = useState<DashboardSummary | null>(null);
  const [orders, setOrders] = useState<Order[]>([]);
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [channelFilter, setChannelFilter] = useState<"all" | "whatsapp" | "app">("all");
  const [approvals, setApprovals] = useState<OwnerApproval[]>([]);
  const [inventory, setInventory] = useState<Product[]>([]);
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [logs, setLogs] = useState<ProcessingLog[]>([]);
  const [notifications, setNotifications] = useState<NotificationReceipt[]>([]);
  const [waInbox, setWaInbox] = useState<WhatsAppInboxMessage[]>([]);
  const [expandedLogId, setExpandedLogId] = useState<string | null>(null);

  // Incoming Official WhatsApp Simulator state
  const [waFromPhone, setWaFromPhone] = useState("+92-300-5550192");
  const [waSenderName, setWaSenderName] = useState("Tariq Mahmood");
  const [waText, setWaText] = useState("2 kg chawal, dedh dozen anday");
  const [waPayment, setWaPayment] = useState<"cash" | "credit">("cash");

  // Quick Add Product form inside Stock tab
  const [newSku, setNewSku] = useState("");
  const [newName, setNewName] = useState("");
  const [newAliases, setNewAliases] = useState("");
  const [newUnit, setNewUnit] = useState("kg");
  const [newPrice, setNewPrice] = useState("");
  const [newStock, setNewStock] = useState("");

  // Teach Bot correction state
  const [teachPhrase, setTeachPhrase] = useState("");
  const [teachSku, setTeachSku] = useState("RICE-01");

  // Unseen Catalog JSON Importer
  const [importJson, setImportJson] = useState("");

  const storeQuery = selectedStoreId === "ALL" ? "" : `store_id=${encodeURIComponent(selectedStoreId)}`;
  const activeStoreForWrite = selectedStoreId === "ALL" ? "STORE-001" : selectedStoreId;

  const loadAll = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    const qs = storeQuery ? `?${storeQuery}` : "";
    const qsAnd = storeQuery ? `&${storeQuery}` : "";
    try {
      const [storesRes, sumRes, ordRes, aprRes, invRes, custRes, logRes, notifRes, inboxRes] =
        await Promise.all([
          apiFetchJson<{ stores: StoreInfo[] }>(`${apiUrl}/api/v1/stores`),
          apiFetchJson<{ summary: DashboardSummary }>(`${apiUrl}/api/v1/dashboard/summary${qs}`),
          apiFetchJson<{ orders: Order[] }>(`${apiUrl}/api/v1/orders?limit=100${qsAnd}`),
          apiFetchJson<{ approvals: OwnerApproval[] }>(
            `${apiUrl}/api/v1/approvals?limit=100${qsAnd}`
          ),
          apiFetchJson<{ inventory: Product[] }>(`${apiUrl}/api/v1/inventory${qs}`),
          apiFetchJson<{ customers: Customer[] }>(`${apiUrl}/api/v1/customers?limit=100`),
          apiFetchJson<{ logs: ProcessingLog[] }>(`${apiUrl}/api/v1/logs?limit=50${qsAnd}`),
          apiFetchJson<{ notifications: NotificationReceipt[] }>(
            `${apiUrl}/api/v1/notifications?limit=40${qsAnd}`
          ),
          apiFetchJson<{ messages: WhatsAppInboxMessage[] }>(
            `${apiUrl}/api/v1/whatsapp/inbox?limit=40${qsAnd}`
          ),
        ]);
      setStores(storesRes.stores || []);
      setSummary(sumRes.summary);
      setOrders(ordRes.orders || []);
      setApprovals(aprRes.approvals || []);
      setInventory(invRes.inventory || []);
      setCustomers(custRes.customers || []);
      setLogs(logRes.logs || []);
      setNotifications(notifRes.notifications || []);
      setWaInbox(inboxRes.messages || []);
      onStatusChange("online");
    } catch (err) {
      onStatusChange("offline");
      setErrorMsg(err instanceof Error ? err.message : "Failed to load dashboard");
    } finally {
      setLoading(false);
    }
  }, [apiUrl, onStatusChange, storeQuery]);

  useEffect(() => {
    loadAll();
  }, [loadAll, refreshSignal]);

  const openUrl = (url: string) => {
    if (Platform.OS === "web" && typeof window !== "undefined") {
      window.open(url, "_blank");
    } else {
      Linking.openURL(url);
    }
  };

  const handleOrderStatus = async (orderId: string, nextStatus: string) => {
    setActionMsg(null);
    setErrorMsg(null);
    try {
      await apiFetchJson(`${apiUrl}/api/v1/orders/${orderId}/status`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ order_status: nextStatus }),
      });
      setActionMsg(`Order ${orderId} updated to ${nextStatus.toUpperCase()}`);
      await loadAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Status update failed");
    }
  };

  const handleResolveApproval = async (
    approvalId: string,
    decisionStatus: "approved" | "rejected"
  ) => {
    setActionMsg(null);
    setErrorMsg(null);
    try {
      await apiFetchJson(`${apiUrl}/api/v1/approvals/${approvalId}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          status: decisionStatus,
          owner_decision:
            decisionStatus === "approved"
              ? "Approved by owner via dashboard"
              : "Rejected by owner via dashboard",
        }),
      });
      setActionMsg(`Decision ${approvalId} marked ${decisionStatus.toUpperCase()}`);
      await loadAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to resolve approval");
    }
  };

  const handleStockAdjust = async (sku: string, storeId: string | undefined, delta: number) => {
    setActionMsg(null);
    setErrorMsg(null);
    const sid = storeId || activeStoreForWrite;
    try {
      await apiFetchJson(
        `${apiUrl}/api/v1/inventory/${sku}/adjust?store_id=${encodeURIComponent(sid)}`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            quantity_changed: delta,
            operation_type: delta > 0 ? "restock" : "deduction",
            reason: "Owner quick dashboard adjustment",
          }),
        }
      );
      setActionMsg(`Stock updated for ${sku} (${delta > 0 ? `+${delta}` : delta})`);
      await loadAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Stock update failed");
    }
  };

  const handleAddProduct = async () => {
    if (!newSku.trim() || !newName.trim() || !newPrice.trim() || !newStock.trim()) {
      setErrorMsg("Enter SKU, item name, price, and stock quantity");
      return;
    }
    setActionMsg(null);
    setErrorMsg(null);
    try {
      await apiFetchJson(`${apiUrl}/api/v1/products`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          store_id: activeStoreForWrite,
          sku: newSku.trim().toUpperCase(),
          name: newName.trim(),
          aliases: newAliases
            .split(",")
            .map((a) => a.trim().toLowerCase())
            .filter(Boolean),
          unit: newUnit.trim() || "kg",
          price: Number(newPrice),
          stock_quantity: Number(newStock),
          low_stock_threshold: 5,
        }),
      });
      setActionMsg(`Added ${newName.trim()} (${newSku.trim().toUpperCase()}) to ${activeStoreForWrite}`);
      setNewSku("");
      setNewName("");
      setNewAliases("");
      setNewPrice("");
      setNewStock("");
      await loadAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not add product");
    }
  };

  const handleTeachBot = async () => {
    if (!teachPhrase.trim() || !teachSku.trim()) return;
    setActionMsg(null);
    setErrorMsg(null);
    try {
      await apiFetchJson(`${apiUrl}/api/v1/agent/learn`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          phrase: teachPhrase.trim(),
          corrected_sku: teachSku.trim(),
          notes: "Owner manual teaching",
        }),
      });
      setActionMsg(`Bot learned: "${teachPhrase.trim()}" -> ${teachSku.trim().toUpperCase()}`);
      setTeachPhrase("");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to save learning");
    }
  };

  const handleSeed = async () => {
    setActionMsg(null);
    setErrorMsg(null);
    try {
      await apiFetchJson(`${apiUrl}/api/v1/seed`, { method: "POST" });
      setActionMsg("Sample stores, catalog & customer seed verified safely.");
      await loadAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Seeding failed");
    }
  };

  const handleImportJson = async () => {
    if (!importJson.trim()) return;
    setActionMsg(null);
    setErrorMsg(null);
    try {
      const parsed = JSON.parse(importJson);
      const body = Array.isArray(parsed) ? { products: parsed } : parsed;
      const res = await apiFetchJson<any>(`${apiUrl}/api/v1/catalog/import`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      setActionMsg(
        `Imported ${res.products_imported} product(s) & ${res.customers_imported} customer(s).`
      );
      setImportJson("");
      await loadAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Invalid JSON import");
    }
  };

  const handleSimulateIncomingWhatsApp = async (overrideText?: string) => {
    const bodyText = (overrideText ?? waText).trim();
    if (!bodyText) return;
    const phoneCheck = validatePhoneInput(waFromPhone);
    if (!phoneCheck.valid) {
      setErrorMsg(phoneCheck.error || "Invalid sender WhatsApp number");
      return;
    }
    setActionMsg(null);
    setErrorMsg(null);
    try {
      const form = new FormData();
      form.append("from_phone", waFromPhone.trim());
      form.append("sender_name", waSenderName.trim() || "WhatsApp Customer");
      form.append("store_id", activeStoreForWrite);
      form.append("input_type", "text");
      form.append("payment_method", waPayment);
      form.append("text", bodyText);
      const res = await apiFetchJson<any>(`${apiUrl}/api/v1/webhooks/whatsapp/simulate`, {
        method: "POST",
        body: form,
      });
      setActionMsg(`WhatsApp processed (${res.inbox_message_id}): ${res.reply}`);
      await loadAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to process WhatsApp message");
    }
  };

  const filteredOrders = orders.filter((o) => {
    const statusOk = statusFilter === "all" || o.order_status === statusFilter;
    const chan = o.order_channel || "app";
    const chanOk = channelFilter === "all" || chan === channelFilter;
    return statusOk && chanOk;
  });

  const pendingCount = approvals.filter((a) => a.status === "pending").length;

  return (
    <View>
      {/* Store Switcher & Add Store Banner */}
      <View style={styles.card}>
        <View style={styles.cardHeader}>
          <Text style={styles.label}>Store Management</Text>
          <Pressable onPress={onAddStorePress} style={styles.actionBtn}>
            <Text style={styles.actionBtnText}>+ Add My Store</Text>
          </Pressable>
        </View>

        <ScrollView
          horizontal
          showsHorizontalScrollIndicator={false}
          contentContainerStyle={styles.filterRow}
        >
          <Pressable
            onPress={() => onSelectStoreId("ALL")}
            style={[styles.filterChip, selectedStoreId === "ALL" && styles.filterChipActive]}
          >
            <Text
              style={[
                styles.filterChipText,
                selectedStoreId === "ALL" && styles.filterChipTextActive,
              ]}
            >
              All Stores ({stores.length})
            </Text>
          </Pressable>
          {stores.map((st) => {
            const active = selectedStoreId === st.store_id;
            return (
              <Pressable
                key={st.store_id}
                onPress={() => onSelectStoreId(st.store_id)}
                style={[styles.filterChip, active && styles.filterChipActive]}
              >
                <Text style={[styles.filterChipText, active && styles.filterChipTextActive]}>
                  {st.name} ({st.store_id})
                </Text>
              </Pressable>
            );
          })}
        </ScrollView>
      </View>

      {/* KPI Summary Bar */}
      <View style={styles.card}>
        <View style={styles.cardHeader}>
          <Text style={styles.label}>Owner Operations Summary</Text>
          <Pressable onPress={loadAll} style={styles.refreshBtn}>
            {loading ? (
              <ActivityIndicator size="small" color={colors.accent} />
            ) : (
              <Text style={styles.refreshText}>Refresh</Text>
            )}
          </Pressable>
        </View>

        <View style={styles.kpiGrid}>
          <View style={styles.kpiBox}>
            <Text style={styles.kpiVal}>Rs {summary?.total_sales_revenue ?? 0}</Text>
            <Text style={styles.kpiLabel}>Sales Revenue</Text>
          </View>
          <View style={styles.kpiBox}>
            <Text style={styles.kpiVal}>{summary?.total_orders ?? 0}</Text>
            <Text style={styles.kpiLabel}>Total Orders</Text>
          </View>
          <View style={[styles.kpiBox, pendingCount > 0 && styles.kpiWarn]}>
            <Text style={[styles.kpiVal, pendingCount > 0 && { color: colors.warning }]}>
              {pendingCount}
            </Text>
            <Text style={styles.kpiLabel}>Needs Decision</Text>
          </View>
          <View style={[styles.kpiBox, (summary?.low_stock_count ?? 0) > 0 && styles.kpiDanger]}>
            <Text
              style={[
                styles.kpiVal,
                (summary?.low_stock_count ?? 0) > 0 && { color: colors.danger },
              ]}
            >
              {summary?.low_stock_count ?? 0}
            </Text>
            <Text style={styles.kpiLabel}>Low / Out Stock</Text>
          </View>
        </View>

        <View style={{ marginTop: 12 }}>
          <SegmentedTabs
            value={tab}
            onChange={setTab}
            options={[
              { key: "orders", label: "Orders" },
              { key: "wa_inbox", label: "WA Inbox", badge: waInbox.length },
              { key: "decisions", label: "Decisions", badge: pendingCount },
              { key: "stock", label: "Stock & Add" },
              { key: "trace", label: "Ledger & Outbox" },
            ]}
          />
        </View>
      </View>

      {actionMsg && (
        <View style={styles.toastSuccess}>
          <Text style={styles.toastSuccessText}>{actionMsg}</Text>
        </View>
      )}
      {errorMsg && (
        <View style={styles.toastError}>
          <Text style={styles.toastErrorText}>{errorMsg}</Text>
        </View>
      )}

      {/* TAB 1: ORDERS BOARD */}
      {tab === "orders" && (
        <View style={styles.card}>
          <Text style={[styles.label, { marginBottom: 8 }]}>Live Orders Board</Text>
          <View style={[styles.actionsRow, { marginBottom: 8 }]}>
            {(["all", "whatsapp", "app"] as const).map((ch) => (
              <Pressable
                key={ch}
                onPress={() => setChannelFilter(ch)}
                style={[styles.filterChip, channelFilter === ch && styles.filterChipActive]}
              >
                <Text
                  style={[
                    styles.filterChipText,
                    channelFilter === ch && styles.filterChipTextActive,
                  ]}
                >
                  {ch === "all" ? "All Channels" : ch === "whatsapp" ? "Via WhatsApp" : "Via App / Web"}
                </Text>
              </Pressable>
            ))}
          </View>
          <ScrollView
            horizontal
            showsHorizontalScrollIndicator={false}
            contentContainerStyle={styles.filterRow}
          >
            {ORDER_FILTERS.map((st) => (
              <Pressable
                key={st}
                onPress={() => setStatusFilter(st)}
                style={[styles.filterChip, statusFilter === st && styles.filterChipActive]}
              >
                <Text
                  style={[
                    styles.filterChipText,
                    statusFilter === st && styles.filterChipTextActive,
                  ]}
                >
                  {st}
                </Text>
              </Pressable>
            ))}
          </ScrollView>

          {filteredOrders.length === 0 ? (
            <Text style={styles.emptyText}>No orders matching this filter yet.</Text>
          ) : (
            filteredOrders.map((order) => (
              <View key={order.order_id} style={styles.itemCard}>
                <View style={styles.cardHeader}>
                  <Text style={styles.itemTitle}>
                    {order.order_id} (v{order.order_version}) · {order.store_id || "STORE-001"}
                  </Text>
                  <View style={styles.actionsRow}>
                    <View
                      style={[
                        styles.statusTag,
                        (order.order_channel || "app") === "whatsapp" && {
                          backgroundColor: colors.successBg,
                        },
                      ]}
                    >
                      <Text
                        style={[
                          styles.statusTagText,
                          (order.order_channel || "app") === "whatsapp" && {
                            color: colors.success,
                          },
                        ]}
                      >
                        {(order.order_channel || "app") === "whatsapp" ? "VIA WHATSAPP" : "VIA APP"}
                      </Text>
                    </View>
                    <View style={styles.statusTag}>
                      <Text style={styles.statusTagText}>{order.order_status.toUpperCase()}</Text>
                    </View>
                  </View>
                </View>
                <Text style={styles.itemSub}>
                  {order.customer_name} ({order.customer_phone}) · {order.payment_method.toUpperCase()} ·{" "}
                  {order.source.toUpperCase()}
                </Text>
                {order.delivery_date && (
                  <Text style={styles.itemSub}>Delivery: {order.delivery_date}</Text>
                )}

                <View style={styles.linesBox}>
                  {order.items.map((it, idx) => (
                    <Text key={idx} style={styles.lineText}>
                      • {it.name}: {it.quantity} {it.unit} @ Rs {it.unit_price}
                      {it.bulk_applied ? " [Bulk]" : ""} = Rs {it.line_total}
                    </Text>
                  ))}
                  <Text style={styles.totalLine}>
                    Total: Rs {order.total_amount}
                    {order.discount > 0 ? ` (Saved Rs ${order.discount})` : ""}
                  </Text>
                </View>

                {order.last_diff && order.last_diff.length > 0 && (
                  <View style={styles.diffBox}>
                    <Text style={styles.diffTitle}>v{order.order_version} Diff:</Text>
                    {order.last_diff.map((d, i) => (
                      <Text key={i} style={styles.diffText}>
                        • [{d.type}] {d.detail}
                      </Text>
                    ))}
                  </View>
                )}

                <View style={styles.actionsRow}>
                  {order.order_status === "new" && (
                    <Pressable
                      onPress={() => handleOrderStatus(order.order_id, "confirmed")}
                      style={styles.actionBtn}
                    >
                      <Text style={styles.actionBtnText}>Confirm</Text>
                    </Pressable>
                  )}
                  {order.order_status === "confirmed" && (
                    <Pressable
                      onPress={() => handleOrderStatus(order.order_id, "packed")}
                      style={styles.actionBtn}
                    >
                      <Text style={styles.actionBtnText}>Mark Packed</Text>
                    </Pressable>
                  )}
                  {order.order_status === "packed" && (
                    <Pressable
                      onPress={() => handleOrderStatus(order.order_id, "delivered")}
                      style={styles.actionBtn}
                    >
                      <Text style={styles.actionBtnText}>Mark Delivered</Text>
                    </Pressable>
                  )}
                  <Pressable
                    onPress={() =>
                      openUrl(`${apiUrl}/api/v1/orders/${order.order_id}/invoice.pdf?lang=en`)
                    }
                    style={styles.outlineBtn}
                  >
                    <Text style={styles.outlineBtnText}>PDF (EN)</Text>
                  </Pressable>
                  <Pressable
                    onPress={() =>
                      openUrl(`${apiUrl}/api/v1/orders/${order.order_id}/invoice.pdf?lang=ur`)
                    }
                    style={styles.outlineBtn}
                  >
                    <Text style={styles.outlineBtnText}>PDF (UR)</Text>
                  </Pressable>
                </View>
              </View>
            ))
          )}
        </View>
      )}

      {/* TAB 1B: OFFICIAL WHATSAPP INBOX & SIMULATOR */}
      {tab === "wa_inbox" && (
        <View>
          <View style={styles.card}>
            <Text style={[styles.label, { marginBottom: 6 }]}>
              Simulate Incoming Official WhatsApp Message → {activeStoreForWrite}
            </Text>
            <Text style={styles.itemSub}>
              Any WhatsApp user can message your store's official WhatsApp number. Our AI processes
              each message, sends a confirmation prompt back to their WhatsApp, and confirms once
              they reply YES.
            </Text>
            <View style={styles.teachRow}>
              <TextInput
                style={[styles.miniInput, { flex: 1 }]}
                value={waFromPhone}
                onChangeText={setWaFromPhone}
                placeholder="Sender WhatsApp (+92-300-...)"
                placeholderTextColor={colors.textMuted}
              />
              <TextInput
                style={[styles.miniInput, { flex: 1 }]}
                value={waSenderName}
                onChangeText={setWaSenderName}
                placeholder="Sender Name"
                placeholderTextColor={colors.textMuted}
              />
            </View>
            <TextInput
              style={[styles.jsonInput, { minHeight: 56 }]}
              value={waText}
              onChangeText={setWaText}
              placeholder="WhatsApp message (e.g. '2 kg chawal' or 'YES' to confirm pending order)"
              placeholderTextColor={colors.textMuted}
              multiline
            />
            <View style={[styles.actionsRow, { marginTop: 8 }]}>
              {(["cash", "credit"] as const).map((pm) => (
                <Pressable
                  key={pm}
                  onPress={() => setWaPayment(pm)}
                  style={[styles.filterChip, waPayment === pm && styles.filterChipActive]}
                >
                  <Text
                    style={[
                      styles.filterChipText,
                      waPayment === pm && styles.filterChipTextActive,
                    ]}
                  >
                    {pm === "cash" ? "Cash" : "Credit"}
                  </Text>
                </Pressable>
              ))}
              <Pressable
                onPress={() => handleSimulateIncomingWhatsApp()}
                style={styles.actionBtn}
              >
                <Text style={styles.actionBtnText}>Receive & Process WA Message</Text>
              </Pressable>
              <Pressable
                onPress={() => handleSimulateIncomingWhatsApp("YES")}
                style={styles.outlineBtn}
              >
                <Text style={styles.outlineBtnText}>Simulate Sender Reply: YES</Text>
              </Pressable>
            </View>
          </View>

          <View style={styles.card}>
            <Text style={[styles.label, { marginBottom: 8 }]}>
              Received WhatsApp Messages ({waInbox.length})
            </Text>
            {waInbox.length === 0 ? (
              <Text style={styles.emptyText}>No incoming WhatsApp messages received yet.</Text>
            ) : (
              waInbox.map((m) => (
                <View key={m.message_id} style={styles.itemCard}>
                  <View style={styles.cardHeader}>
                    <Text style={styles.itemTitle}>
                      {m.sender_name} ({m.from_phone}) · {m.store_id}
                    </Text>
                    <Text style={styles.statusTagText}>{m.processing_status.toUpperCase()}</Text>
                  </View>
                  <Text style={styles.lineText}>Incoming ({m.input_type}): {m.body}</Text>
                  {m.order_id && <Text style={styles.itemSub}>Order: {m.order_id}</Text>}
                  {m.bot_reply && (
                    <Text style={[styles.itemSub, { color: colors.accent }]}>
                      AI Reply Sent: {m.bot_reply}
                    </Text>
                  )}
                </View>
              ))
            )}
          </View>
        </View>
      )}

      {/* TAB 2: NEEDS YOUR DECISION & BOT LEARNING */}
      {tab === "decisions" && (
        <View>
          <View style={styles.card}>
            <Text style={[styles.label, { marginBottom: 10 }]}>
              Needs Your Decision ({pendingCount} Pending)
            </Text>
            {approvals.length === 0 ? (
              <Text style={styles.emptyText}>No owner approval requests or escalations yet.</Text>
            ) : (
              approvals.map((apr) => (
                <View key={apr.approval_id} style={styles.itemCard}>
                  <View style={styles.cardHeader}>
                    <Text style={styles.itemTitle}>
                      {apr.risk_type.toUpperCase()} · {apr.approval_id}
                    </Text>
                    <Text
                      style={[
                        styles.statusTagText,
                        {
                          color:
                            apr.status === "pending"
                              ? colors.warning
                              : apr.status === "approved"
                              ? colors.success
                              : colors.danger,
                        },
                      ]}
                    >
                      {apr.status.toUpperCase()}
                    </Text>
                  </View>
                  <Text style={styles.lineText}>{apr.reason}</Text>
                  {apr.requested_amount > 0 && (
                    <Text style={styles.itemSub}>Requested Amount: Rs {apr.requested_amount}</Text>
                  )}
                  {apr.owner_decision && (
                    <Text style={styles.itemSub}>Decision: {apr.owner_decision}</Text>
                  )}
                  {apr.status === "pending" && (
                    <View style={[styles.actionsRow, { marginTop: 8 }]}>
                      <Pressable
                        onPress={() => handleResolveApproval(apr.approval_id, "approved")}
                        style={styles.actionBtn}
                      >
                        <Text style={styles.actionBtnText}>✓ One-Tap Approve</Text>
                      </Pressable>
                      <Pressable
                        onPress={() => handleResolveApproval(apr.approval_id, "rejected")}
                        style={styles.rejectBtn}
                      >
                        <Text style={styles.rejectBtnText}>✕ Reject</Text>
                      </Pressable>
                    </View>
                  )}
                </View>
              ))
            )}
          </View>

          <View style={styles.card}>
            <Text style={[styles.label, { marginBottom: 8 }]}>
              Teach Bot Matching (Owner Corrections)
            </Text>
            <Text style={styles.itemSub}>
              Map a messy phrase/alias to a catalog SKU so future customer orders auto-resolve to your correction.
            </Text>
            <View style={styles.teachRow}>
              <TextInput
                style={[styles.miniInput, { flex: 1.4 }]}
                value={teachPhrase}
                onChangeText={setTeachPhrase}
                placeholder="Phrase (e.g. chawal, basmati)"
                placeholderTextColor={colors.textMuted}
              />
              <TextInput
                style={[styles.miniInput, { flex: 1 }]}
                value={teachSku}
                onChangeText={setTeachSku}
                placeholder="SKU (e.g. RICE-01)"
                placeholderTextColor={colors.textMuted}
              />
              <Pressable onPress={handleTeachBot} style={styles.actionBtn}>
                <Text style={styles.actionBtnText}>Save</Text>
              </Pressable>
            </View>
          </View>
        </View>
      )}

      {/* TAB 3: LIVE STOCK, ADD ITEM & DYNAMIC IMPORT */}
      {tab === "stock" && (
        <View>
          <View style={styles.card}>
            <Text style={[styles.label, { marginBottom: 8 }]}>
              Add Stock Item to {activeStoreForWrite}
            </Text>
            <View style={styles.teachRow}>
              <TextInput
                style={[styles.miniInput, { flex: 0.8 }]}
                value={newSku}
                onChangeText={setNewSku}
                placeholder="SKU (e.g. TEA-01)"
                placeholderTextColor={colors.textMuted}
              />
              <TextInput
                style={[styles.miniInput, { flex: 1.4 }]}
                value={newName}
                onChangeText={setNewName}
                placeholder="Product Name"
                placeholderTextColor={colors.textMuted}
              />
            </View>
            <View style={[styles.teachRow, { marginTop: 6 }]}>
              <TextInput
                style={[styles.miniInput, { flex: 1.3 }]}
                value={newAliases}
                onChangeText={setNewAliases}
                placeholder="Aliases (chai, patti)"
                placeholderTextColor={colors.textMuted}
              />
              <TextInput
                style={[styles.miniInput, { flex: 0.6 }]}
                value={newUnit}
                onChangeText={setNewUnit}
                placeholder="Unit"
                placeholderTextColor={colors.textMuted}
              />
              <TextInput
                style={[styles.miniInput, { flex: 0.7 }]}
                value={newPrice}
                onChangeText={setNewPrice}
                placeholder="Price"
                placeholderTextColor={colors.textMuted}
                keyboardType="numeric"
              />
              <TextInput
                style={[styles.miniInput, { flex: 0.7 }]}
                value={newStock}
                onChangeText={setNewStock}
                placeholder="Qty"
                placeholderTextColor={colors.textMuted}
                keyboardType="numeric"
              />
            </View>
            <Pressable onPress={handleAddProduct} style={[styles.actionBtn, { marginTop: 8 }]}>
              <Text style={styles.actionBtnText}>Add Item to Store</Text>
            </Pressable>
          </View>

          <View style={styles.card}>
            <View style={styles.cardHeader}>
              <Text style={styles.label}>Live Inventory & Alerts</Text>
              <Pressable onPress={handleSeed} style={styles.outlineBtn}>
                <Text style={styles.outlineBtnText}>Seed Sample Data</Text>
              </Pressable>
            </View>

            {inventory.map((prod) => (
              <View key={`${prod.store_id || "STORE-001"}-${prod.sku}`} style={styles.itemCard}>
                <View style={styles.cardHeader}>
                  <Text style={styles.itemTitle}>
                    {prod.sku} · {prod.name} ({prod.store_id || "STORE-001"})
                  </Text>
                  <Text
                    style={[
                      styles.statusTagText,
                      {
                        color: prod.is_out_of_stock
                          ? colors.danger
                          : prod.is_low_stock
                          ? colors.warning
                          : colors.success,
                      },
                    ]}
                  >
                    {prod.is_out_of_stock
                      ? "OUT OF STOCK"
                      : prod.is_low_stock
                      ? "LOW STOCK"
                      : "IN STOCK"}
                  </Text>
                </View>
                <Text style={styles.itemSub}>
                  Stock: {prod.stock_quantity} {prod.unit} · Price: Rs {prod.price}/{prod.unit} ·
                  Aliases: {prod.aliases.join(", ")}
                </Text>
                {prod.bulk_rules?.length > 0 && (
                  <Text style={styles.itemSub}>
                    Bulk:{" "}
                    {prod.bulk_rules
                      .map((b) => b.description || `${b.min_quantity}+ @ ${b.unit_price}`)
                      .join(" | ")}
                  </Text>
                )}
                <View style={[styles.actionsRow, { marginTop: 8 }]}>
                  <Pressable
                    onPress={() => handleStockAdjust(prod.sku, prod.store_id, 10)}
                    style={styles.outlineBtn}
                  >
                    <Text style={styles.outlineBtnText}>+10 {prod.unit}</Text>
                  </Pressable>
                  <Pressable
                    onPress={() => handleStockAdjust(prod.sku, prod.store_id, -1)}
                    style={styles.outlineBtn}
                  >
                    <Text style={styles.outlineBtnText}>-1 {prod.unit}</Text>
                  </Pressable>
                </View>
              </View>
            ))}
          </View>

          <View style={styles.card}>
            <Text style={[styles.label, { marginBottom: 6 }]}>
              Dynamic Catalog / Customer JSON Importer
            </Text>
            <Text style={styles.itemSub}>
              Paste unseen judging catalog JSON with products and/or customers arrays to update prices, stock, and customers live.
            </Text>
            <TextInput
              style={styles.jsonInput}
              value={importJson}
              onChangeText={setImportJson}
              placeholder='{"products": [...], "customers": [...]}'
              placeholderTextColor={colors.textMuted}
              multiline
            />
            <Pressable onPress={handleImportJson} style={[styles.actionBtn, { marginTop: 8 }]}>
              <Text style={styles.actionBtnText}>Import JSON Live</Text>
            </Pressable>
          </View>
        </View>
      )}

      {/* TAB 4: EXPORTS, CREDIT LEDGER, WHATSAPP OUTBOX & AI TRACE */}
      {tab === "trace" && (
        <View>
          <View style={styles.card}>
            <Text style={[styles.label, { marginBottom: 10 }]}>Exports & Reports</Text>
            <View style={styles.actionsRow}>
              <Pressable
                onPress={() =>
                  openUrl(
                    `${apiUrl}/api/v1/exports/stock.csv${storeQuery ? `?${storeQuery}` : ""}`
                  )
                }
                style={styles.actionBtn}
              >
                <Text style={styles.actionBtnText}>Download Stock Sheet (CSV)</Text>
              </Pressable>
              <Pressable
                onPress={() =>
                  openUrl(
                    `${apiUrl}/api/v1/exports/ledger.csv${storeQuery ? `?${storeQuery}` : ""}`
                  )
                }
                style={styles.actionBtn}
              >
                <Text style={styles.actionBtnText}>Download Sales & Credit Ledger (CSV)</Text>
              </Pressable>
            </View>
          </View>

          <View style={styles.card}>
            <Text style={[styles.label, { marginBottom: 10 }]}>
              Outbound WhatsApp / OTP Messages ({notifications.length})
            </Text>
            {notifications.length === 0 ? (
              <Text style={styles.emptyText}>No outbound messages dispatched yet.</Text>
            ) : (
              notifications.slice(0, 12).map((n) => (
                <View key={n.notification_id} style={styles.itemCard}>
                  <View style={styles.cardHeader}>
                    <Text style={styles.itemTitle}>
                      To {n.recipient_phone} · {n.message_type}
                    </Text>
                    <Text style={styles.statusTagText}>
                      {n.provider} ({n.status})
                    </Text>
                  </View>
                  <Text style={styles.lineText} numberOfLines={3}>
                    {n.body}
                  </Text>
                </View>
              ))
            )}
          </View>

          <View style={styles.card}>
            <Text style={[styles.label, { marginBottom: 10 }]}>Customer Credit Ledger</Text>
            {customers.map((c) => (
              <View key={c.customer_id} style={styles.itemCard}>
                <View style={styles.cardHeader}>
                  <Text style={styles.itemTitle}>
                    {c.name} ({c.customer_type})
                  </Text>
                  <Text style={styles.totalLine}>
                    Balance: Rs {c.current_credit_balance} / {c.credit_limit}
                  </Text>
                </View>
                <Text style={styles.itemSub}>{c.phone}</Text>
              </View>
            ))}
          </View>

          <View style={styles.card}>
            <Text style={[styles.label, { marginBottom: 10 }]}>
              AI Pipeline Trace & Token Logs ({logs.length})
            </Text>
            {logs.map((lg) => {
              const expanded = expandedLogId === lg.log_id;
              return (
                <Pressable
                  key={lg.log_id}
                  onPress={() => setExpandedLogId(expanded ? null : lg.log_id)}
                  style={styles.itemCard}
                >
                  <View style={styles.cardHeader}>
                    <Text style={styles.itemTitle}>
                      {lg.input_type.toUpperCase()} · {lg.processing_stage}
                    </Text>
                    <Text style={styles.itemSub}>
                      {lg.token_usage?.total_tokens ?? 0} tok · {Math.round(lg.processing_time)} ms
                    </Text>
                  </View>
                  <Text style={styles.itemSub}>
                    Confidence: {Math.round((lg.confidence || 0) * 100)}% · Status: {lg.status}
                    {lg.risk_flags?.length ? ` · Flags: ${lg.risk_flags.join(", ")}` : ""}
                  </Text>
                  {expanded && (
                    <View style={styles.traceJsonBox}>
                      <Text style={styles.traceJsonText} selectable>
                        {JSON.stringify(
                          {
                            log_id: lg.log_id,
                            store_id: lg.store_id,
                            order_id: lg.order_id,
                            token_usage: lg.token_usage,
                            extracted_data: lg.extracted_data,
                          },
                          null,
                          2
                        )}
                      </Text>
                    </View>
                  )}
                </Pressable>
              );
            })}
          </View>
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
    marginBottom: 8,
  },
  label: {
    fontSize: 15,
    fontWeight: "700",
    color: colors.text,
  },
  refreshBtn: {
    backgroundColor: colors.surfaceAlt,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 8,
    paddingHorizontal: 10,
    paddingVertical: 5,
  },
  refreshText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.accent,
  },
  kpiGrid: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 8,
  },
  kpiBox: {
    flexGrow: 1,
    minWidth: "45%",
    backgroundColor: colors.bg,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 12,
    padding: 10,
  },
  kpiWarn: {
    borderColor: colors.warning,
    backgroundColor: colors.warningBg,
  },
  kpiDanger: {
    borderColor: colors.danger,
    backgroundColor: colors.dangerBg,
  },
  kpiVal: {
    fontSize: 18,
    fontWeight: "800",
    color: colors.accent,
  },
  kpiLabel: {
    fontSize: 11,
    color: colors.textMuted,
    marginTop: 2,
  },
  toastSuccess: {
    backgroundColor: colors.successBg,
    borderWidth: 1,
    borderColor: colors.success,
    borderRadius: 12,
    padding: 10,
    marginBottom: 12,
  },
  toastSuccessText: {
    fontSize: 13,
    color: colors.success,
    fontWeight: "600",
  },
  toastError: {
    backgroundColor: colors.dangerBg,
    borderWidth: 1,
    borderColor: colors.danger,
    borderRadius: 12,
    padding: 10,
    marginBottom: 12,
  },
  toastErrorText: {
    fontSize: 13,
    color: colors.danger,
    fontWeight: "600",
  },
  filterRow: {
    gap: 8,
    paddingBottom: 6,
  },
  filterChip: {
    backgroundColor: colors.bg,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 999,
    paddingHorizontal: 10,
    paddingVertical: 6,
    marginRight: 6,
  },
  filterChipActive: {
    backgroundColor: colors.accent,
    borderColor: colors.accent,
  },
  filterChipText: {
    fontSize: 11,
    fontWeight: "700",
    color: colors.textMuted,
  },
  filterChipTextActive: {
    color: colors.accentText,
  },
  emptyText: {
    fontSize: 13,
    color: colors.textMuted,
    paddingVertical: 12,
  },
  itemCard: {
    backgroundColor: colors.bg,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 12,
    padding: 12,
    marginBottom: 10,
  },
  itemTitle: {
    fontSize: 13,
    fontWeight: "700",
    color: colors.text,
    flex: 1,
    marginRight: 8,
  },
  itemSub: {
    fontSize: 12,
    color: colors.textMuted,
    marginBottom: 4,
  },
  statusTag: {
    backgroundColor: colors.surfaceAlt,
    borderRadius: 6,
    paddingHorizontal: 8,
    paddingVertical: 3,
  },
  statusTagText: {
    fontSize: 11,
    fontWeight: "700",
    color: colors.accent,
  },
  linesBox: {
    marginTop: 6,
    marginBottom: 6,
    paddingTop: 6,
    borderTopWidth: 1,
    borderTopColor: colors.border,
  },
  lineText: {
    fontSize: 12,
    color: colors.text,
    marginBottom: 2,
  },
  totalLine: {
    fontSize: 13,
    fontWeight: "800",
    color: colors.accent,
    marginTop: 4,
  },
  diffBox: {
    backgroundColor: colors.warningBg,
    borderWidth: 1,
    borderColor: colors.warning,
    borderRadius: 8,
    padding: 8,
    marginBottom: 8,
  },
  diffTitle: {
    fontSize: 11,
    fontWeight: "700",
    color: colors.warning,
  },
  diffText: {
    fontSize: 11,
    color: colors.text,
  },
  actionsRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 8,
    marginTop: 4,
  },
  actionBtn: {
    backgroundColor: colors.accent,
    borderRadius: 8,
    paddingHorizontal: 12,
    paddingVertical: 7,
    alignItems: "center",
  },
  actionBtnText: {
    fontSize: 12,
    fontWeight: "800",
    color: colors.accentText,
  },
  rejectBtn: {
    backgroundColor: colors.dangerBg,
    borderWidth: 1,
    borderColor: colors.danger,
    borderRadius: 8,
    paddingHorizontal: 12,
    paddingVertical: 7,
  },
  rejectBtnText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.danger,
  },
  outlineBtn: {
    backgroundColor: colors.surfaceAlt,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 8,
    paddingHorizontal: 10,
    paddingVertical: 7,
  },
  outlineBtnText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.text,
  },
  teachRow: {
    flexDirection: "row",
    gap: 8,
    marginTop: 8,
    alignItems: "center",
  },
  miniInput: {
    backgroundColor: colors.bg,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 8,
    paddingHorizontal: 10,
    paddingVertical: 8,
    color: colors.text,
    fontSize: 12,
  },
  jsonInput: {
    backgroundColor: colors.bg,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 10,
    padding: 10,
    minHeight: 80,
    color: colors.text,
    fontSize: 12,
    marginTop: 8,
    textAlignVertical: "top",
  },
  traceJsonBox: {
    marginTop: 8,
    backgroundColor: colors.surface,
    borderRadius: 8,
    padding: 8,
  },
  traceJsonText: {
    fontSize: 11,
    color: colors.text,
    fontFamily: Platform.OS === "web" ? "monospace" : undefined,
  },
});
