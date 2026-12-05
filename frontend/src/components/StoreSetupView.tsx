import React, { useState } from "react";
import { Pressable, StyleSheet, Text, TextInput, View } from "react-native";
import {
  StoreInfo,
  apiFetchJson,
  cardShadow,
  colors,
  validatePhoneInput,
} from "../theme";
import { PrimaryButton } from "./CommonUI";

type DraftItem = {
  sku: string;
  name: string;
  aliases: string;
  unit: string;
  price: string;
  stock_quantity: string;
  low_stock_threshold: string;
  bulk_min_qty: string;
  bulk_price: string;
};

const emptyDraftItem = (idx: number): DraftItem => ({
  sku: `ITEM-0${idx}`,
  name: "",
  aliases: "",
  unit: "kg",
  price: "",
  stock_quantity: "",
  low_stock_threshold: "5",
  bulk_min_qty: "",
  bulk_price: "",
});

export function StoreSetupView({
  apiUrl,
  authToken,
  defaultPhone,
  onStoreCreated,
  onCancel,
}: {
  apiUrl: string;
  authToken: string;
  defaultPhone: string;
  onStoreCreated: (store: StoreInfo) => void;
  onCancel?: () => void;
}) {
  const [name, setName] = useState("");
  const [location, setLocation] = useState("");
  const [phone, setPhone] = useState(defaultPhone);
  const [description, setDescription] = useState("");
  const [items, setItems] = useState<DraftItem[]>([emptyDraftItem(1)]);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const updateItem = (idx: number, field: keyof DraftItem, val: string) => {
    setItems((prev) => prev.map((it, i) => (i === idx ? { ...it, [field]: val } : it)));
  };

  const addStarterItems = () => {
    setItems([
      {
        sku: "RICE-01",
        name: "Super Kernel Basmati Rice",
        aliases: "chawal, basmati",
        unit: "kg",
        price: "320",
        stock_quantity: "45",
        low_stock_threshold: "10",
        bulk_min_qty: "10",
        bulk_price: "300",
      },
      {
        sku: "MILK-02",
        name: "Tarang Tea Whitener (1L)",
        aliases: "doodh, tarang",
        unit: "pack",
        price: "270",
        stock_quantity: "24",
        low_stock_threshold: "6",
        bulk_min_qty: "12",
        bulk_price: "260",
      },
      {
        sku: "SUG-01",
        name: "White Refined Sugar",
        aliases: "cheeni, sugar",
        unit: "kg",
        price: "155",
        stock_quantity: "120",
        low_stock_threshold: "20",
        bulk_min_qty: "25",
        bulk_price: "148",
      },
    ]);
  };

  const handleSubmit = async () => {
    setErrorMsg(null);
    if (!name.trim() || !location.trim()) {
      setErrorMsg("Store name and location are required");
      return;
    }
    const phoneCheck = validatePhoneInput(phone);
    if (!phoneCheck.valid) {
      setErrorMsg(phoneCheck.error || "Invalid store contact number");
      return;
    }

    const preparedItems = [];
    for (const it of items) {
      if (!it.name.trim()) continue;
      const priceNum = Number(it.price);
      const stockNum = Number(it.stock_quantity);
      if (Number.isNaN(priceNum) || priceNum < 0) {
        setErrorMsg(`Invalid price for "${it.name}"`);
        return;
      }
      if (Number.isNaN(stockNum) || stockNum < 0) {
        setErrorMsg(`Invalid stock quantity for "${it.name}"`);
        return;
      }
      const bulkRules = [];
      if (it.bulk_min_qty.trim() && it.bulk_price.trim()) {
        bulkRules.push({
          min_quantity: Number(it.bulk_min_qty),
          unit_price: Number(it.bulk_price),
          description: `${it.bulk_min_qty}+ ${it.unit}: Rs ${it.bulk_price}/${it.unit}`,
        });
      }
      preparedItems.push({
        sku: it.sku.trim() || undefined,
        name: it.name.trim(),
        aliases: it.aliases
          .split(",")
          .map((a) => a.trim().toLowerCase())
          .filter(Boolean),
        unit: it.unit.trim() || "kg",
        price: priceNum,
        stock_quantity: stockNum,
        low_stock_threshold: Number(it.low_stock_threshold) || 5,
        bulk_rules: bulkRules,
      });
    }

    setLoading(true);
    try {
      const res = await apiFetchJson<{ store: StoreInfo }>(`${apiUrl}/api/v1/stores`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${authToken}`,
        },
        body: JSON.stringify({
          name: name.trim(),
          location: location.trim(),
          phone: phone.trim(),
          description: description.trim(),
          initial_items: preparedItems,
        }),
      });
      onStoreCreated(res.store);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to create store");
    } finally {
      setLoading(false);
    }
  };

  return (
    <View style={styles.card}>
      <View style={styles.headerRow}>
        <Text style={styles.title}>Add Your Store & Initial Stock</Text>
        {onCancel && (
          <Pressable onPress={onCancel} style={styles.cancelBtn}>
            <Text style={styles.cancelText}>Back</Text>
          </Pressable>
        )}
      </View>
      <Text style={styles.subtitle}>
        Register your kiryana or wholesale store with location, contact number, and current stock so
        customers can order right away.
      </Text>

      <Text style={styles.fieldLabel}>Store Name *</Text>
      <TextInput
        style={styles.input}
        value={name}
        onChangeText={setName}
        placeholder="e.g. Al-Madina Kiryana & Wholesale"
        placeholderTextColor={colors.textMuted}
      />

      <Text style={styles.fieldLabel}>Location / Address *</Text>
      <TextInput
        style={styles.input}
        value={location}
        onChangeText={setLocation}
        placeholder="e.g. Main Bazaar, Attock"
        placeholderTextColor={colors.textMuted}
      />

      <Text style={styles.fieldLabel}>Store WhatsApp / Mobile Number *</Text>
      <TextInput
        style={styles.input}
        value={phone}
        onChangeText={setPhone}
        placeholder="+92-300-..."
        placeholderTextColor={colors.textMuted}
        keyboardType="phone-pad"
      />

      <Text style={styles.fieldLabel}>Description</Text>
      <TextInput
        style={styles.input}
        value={description}
        onChangeText={setDescription}
        placeholder="Groceries, dairy, rice & wholesale supplies"
        placeholderTextColor={colors.textMuted}
      />

      <View style={styles.stockHeader}>
        <Text style={styles.sectionTitle}>Current Stock Items ({items.length})</Text>
        <Pressable onPress={addStarterItems} style={styles.outlineBtn}>
          <Text style={styles.outlineText}>Prefill Starter Items</Text>
        </Pressable>
      </View>

      {items.map((it, idx) => (
        <View key={idx} style={styles.itemBox}>
          <View style={styles.headerRow}>
            <Text style={styles.itemLabel}>Item #{idx + 1}</Text>
            {items.length > 1 && (
              <Pressable onPress={() => setItems((p) => p.filter((_, i) => i !== idx))}>
                <Text style={styles.removeText}>Remove</Text>
              </Pressable>
            )}
          </View>

          <View style={styles.rowGap}>
            <TextInput
              style={[styles.miniInput, { flex: 0.7 }]}
              value={it.sku}
              onChangeText={(v) => updateItem(idx, "sku", v)}
              placeholder="SKU"
              placeholderTextColor={colors.textMuted}
            />
            <TextInput
              style={[styles.miniInput, { flex: 1.5 }]}
              value={it.name}
              onChangeText={(v) => updateItem(idx, "name", v)}
              placeholder="Item Name *"
              placeholderTextColor={colors.textMuted}
            />
          </View>

          <View style={[styles.rowGap, { marginTop: 6 }]}>
            <TextInput
              style={[styles.miniInput, { flex: 1.3 }]}
              value={it.aliases}
              onChangeText={(v) => updateItem(idx, "aliases", v)}
              placeholder="Aliases (e.g. chawal, rice)"
              placeholderTextColor={colors.textMuted}
            />
            <TextInput
              style={[styles.miniInput, { flex: 0.7 }]}
              value={it.unit}
              onChangeText={(v) => updateItem(idx, "unit", v)}
              placeholder="Unit (kg)"
              placeholderTextColor={colors.textMuted}
            />
          </View>

          <View style={[styles.rowGap, { marginTop: 6 }]}>
            <TextInput
              style={styles.miniInput}
              value={it.price}
              onChangeText={(v) => updateItem(idx, "price", v)}
              placeholder="Price (Rs) *"
              placeholderTextColor={colors.textMuted}
              keyboardType="numeric"
            />
            <TextInput
              style={styles.miniInput}
              value={it.stock_quantity}
              onChangeText={(v) => updateItem(idx, "stock_quantity", v)}
              placeholder="Stock Qty *"
              placeholderTextColor={colors.textMuted}
              keyboardType="numeric"
            />
            <TextInput
              style={styles.miniInput}
              value={it.low_stock_threshold}
              onChangeText={(v) => updateItem(idx, "low_stock_threshold", v)}
              placeholder="Low Alert"
              placeholderTextColor={colors.textMuted}
              keyboardType="numeric"
            />
          </View>

          <View style={[styles.rowGap, { marginTop: 6 }]}>
            <TextInput
              style={styles.miniInput}
              value={it.bulk_min_qty}
              onChangeText={(v) => updateItem(idx, "bulk_min_qty", v)}
              placeholder="Bulk Min Qty (opt)"
              placeholderTextColor={colors.textMuted}
              keyboardType="numeric"
            />
            <TextInput
              style={styles.miniInput}
              value={it.bulk_price}
              onChangeText={(v) => updateItem(idx, "bulk_price", v)}
              placeholder="Bulk Price Rs (opt)"
              placeholderTextColor={colors.textMuted}
              keyboardType="numeric"
            />
          </View>
        </View>
      ))}

      <Pressable
        onPress={() => setItems((p) => [...p, emptyDraftItem(p.length + 1)])}
        style={styles.addRowBtn}
      >
        <Text style={styles.addRowText}>+ Add Another Stock Item</Text>
      </Pressable>

      {errorMsg && (
        <View style={styles.errorBox}>
          <Text style={styles.errorText}>{errorMsg}</Text>
        </View>
      )}

      <View style={{ marginTop: 14 }}>
        <PrimaryButton
          label="Create Store & Launch Dashboard"
          loadingLabel="Creating Store..."
          loading={loading}
          disabled={loading}
          onPress={handleSubmit}
        />
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    backgroundColor: colors.surface,
    borderRadius: 18,
    borderWidth: 1,
    borderColor: colors.border,
    padding: 18,
    marginBottom: 16,
    ...cardShadow,
  },
  headerRow: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    marginBottom: 6,
  },
  title: {
    fontSize: 18,
    fontWeight: "800",
    color: colors.text,
  },
  subtitle: {
    fontSize: 12,
    color: colors.textMuted,
    marginBottom: 10,
    lineHeight: 18,
  },
  cancelBtn: {
    backgroundColor: colors.surfaceAlt,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 8,
    paddingHorizontal: 10,
    paddingVertical: 5,
  },
  cancelText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.accent,
  },
  fieldLabel: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textMuted,
    marginTop: 8,
    marginBottom: 4,
  },
  input: {
    backgroundColor: colors.bg,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 10,
    paddingHorizontal: 12,
    paddingVertical: 10,
    color: colors.text,
    fontSize: 14,
  },
  stockHeader: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    marginTop: 16,
    marginBottom: 8,
  },
  sectionTitle: {
    fontSize: 14,
    fontWeight: "800",
    color: colors.accent,
  },
  outlineBtn: {
    backgroundColor: colors.surfaceAlt,
    borderWidth: 1,
    borderColor: colors.accent,
    borderRadius: 8,
    paddingHorizontal: 10,
    paddingVertical: 5,
  },
  outlineText: {
    fontSize: 11,
    fontWeight: "700",
    color: colors.accent,
  },
  itemBox: {
    backgroundColor: colors.bg,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 12,
    padding: 10,
    marginBottom: 10,
  },
  itemLabel: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.text,
  },
  removeText: {
    fontSize: 11,
    fontWeight: "700",
    color: colors.danger,
  },
  rowGap: {
    flexDirection: "row",
    gap: 6,
  },
  miniInput: {
    flex: 1,
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 8,
    paddingHorizontal: 8,
    paddingVertical: 7,
    color: colors.text,
    fontSize: 12,
  },
  addRowBtn: {
    backgroundColor: colors.surfaceAlt,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 10,
    paddingVertical: 10,
    alignItems: "center",
  },
  addRowText: {
    fontSize: 13,
    fontWeight: "700",
    color: colors.accent,
  },
  errorBox: {
    marginTop: 10,
    backgroundColor: colors.dangerBg,
    borderWidth: 1,
    borderColor: colors.danger,
    borderRadius: 10,
    padding: 10,
  },
  errorText: {
    fontSize: 13,
    color: colors.danger,
    fontWeight: "600",
  },
});
