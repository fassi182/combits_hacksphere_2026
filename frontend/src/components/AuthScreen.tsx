import React, { useState } from "react";
import { Pressable, StyleSheet, Text, TextInput, View } from "react-native";
import {
  Customer,
  StoreInfo,
  UserAccount,
  apiFetchJson,
  cardShadow,
  colors,
  validatePhoneInput,
} from "../theme";
import { PrimaryButton } from "./CommonUI";

export type AuthSuccessPayload = {
  token: string;
  user: UserAccount;
  customer: Customer | null;
  ownedStores: StoreInfo[];
};

export function AuthScreen({
  apiUrl,
  onAuthenticated,
  onStatusChange,
}: {
  apiUrl: string;
  onAuthenticated: (auth: AuthSuccessPayload) => void;
  onStatusChange: (status: "online" | "offline") => void;
}) {
  const [phone, setPhone] = useState("+92-300-5550192");
  const [name, setName] = useState("Tariq Mahmood");
  const [customerType, setCustomerType] = useState<"household" | "wholesale">("household");

  const [step, setStep] = useState<"phone" | "otp">("phone");
  const [otp, setOtp] = useState("");
  const [demoOtp, setDemoOtp] = useState<string | null>(null);
  const [infoMsg, setInfoMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const handleRequestOtp = async () => {
    setErrorMsg(null);
    setInfoMsg(null);
    const check = validatePhoneInput(phone);
    if (!check.valid) {
      setErrorMsg(check.error || "Invalid mobile number");
      return;
    }
    setLoading(true);
    try {
      const res = await apiFetchJson<any>(`${apiUrl}/api/v1/auth/request-otp`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          phone: phone.trim(),
          name: name.trim() || undefined,
          customer_type: customerType,
        }),
      });
      onStatusChange("online");
      setPhone(res.phone);
      setDemoOtp(res.demo_otp || null);
      setInfoMsg(res.message);
      setStep("otp");
    } catch (err) {
      onStatusChange("offline");
      setErrorMsg(err instanceof Error ? err.message : "Could not send OTP");
    } finally {
      setLoading(false);
    }
  };

  const handleVerifyOtp = async () => {
    setErrorMsg(null);
    if (!/^\d{6}$/.test(otp.trim())) {
      setErrorMsg("Enter the 6-digit numeric OTP code");
      return;
    }
    setLoading(true);
    try {
      const res = await apiFetchJson<any>(`${apiUrl}/api/v1/auth/verify-otp`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          phone: phone.trim(),
          otp: otp.trim(),
          name: name.trim() || undefined,
          customer_type: customerType,
        }),
      });
      onStatusChange("online");
      onAuthenticated({
        token: res.token,
        user: res.user,
        customer: res.customer || null,
        ownedStores: res.owned_stores || [],
      });
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "OTP verification failed");
    } finally {
      setLoading(false);
    }
  };

  return (
    <View style={styles.card}>
      <Text style={styles.title}>Register or Sign In with Mobile OTP</Text>
      <Text style={styles.subtitle}>
        Enter your mobile number to receive a 6-digit verification code. After login, choose to
        order as a customer or add & manage your own store.
      </Text>

      <View style={styles.presetRow}>
        <Pressable
          onPress={() => {
            setPhone("+92-300-5550192");
            setName("Tariq Mahmood");
            setCustomerType("household");
            setStep("phone");
            setOtp("");
            setErrorMsg(null);
          }}
          style={styles.presetChip}
        >
          <Text style={styles.presetText}>Demo Customer: Tariq (+92-300-5550192)</Text>
        </Pressable>
        <Pressable
          onPress={() => {
            setPhone("03219876543");
            setName("Store Owner");
            setCustomerType("wholesale");
            setStep("phone");
            setOtp("");
            setErrorMsg(null);
          }}
          style={styles.presetChip}
        >
          <Text style={styles.presetText}>New WhatsApp (0321-9876543)</Text>
        </Pressable>
        <Pressable
          onPress={() => {
            setPhone("03991234567");
            setName("No WhatsApp User");
            setCustomerType("household");
            setStep("phone");
            setOtp("");
            setErrorMsg(null);
          }}
          style={[styles.presetChip, { borderColor: colors.danger }]}
        >
          <Text style={[styles.presetText, { color: colors.danger }]}>
            Test Non-WhatsApp (0399...)
          </Text>
        </Pressable>
      </View>

      <Text style={styles.fieldLabel}>Mobile Number *</Text>
      <TextInput
        style={styles.input}
        value={phone}
        onChangeText={setPhone}
        placeholder="03005550192 or +92-300-5550192"
        placeholderTextColor={colors.textMuted}
        keyboardType="phone-pad"
        editable={step === "phone" && !loading}
      />

      <Text style={styles.fieldLabel}>Full Name</Text>
      <TextInput
        style={styles.input}
        value={name}
        onChangeText={setName}
        placeholder="Your full name"
        placeholderTextColor={colors.textMuted}
        editable={step === "phone" && !loading}
      />

      <Text style={styles.fieldLabel}>Default Account Type</Text>
      <View style={styles.pillRow}>
        {(["household", "wholesale"] as const).map((t) => (
          <Pressable
            key={t}
            disabled={step !== "phone" || loading}
            onPress={() => setCustomerType(t)}
            style={[styles.miniPill, customerType === t && styles.miniPillActive]}
          >
            <Text style={[styles.miniPillText, customerType === t && styles.miniPillTextActive]}>
              {t === "household" ? "Household" : "Wholesale"}
            </Text>
          </Pressable>
        ))}
      </View>

      {errorMsg && (
        <View style={styles.errorBox}>
          <Text style={styles.errorText}>{errorMsg}</Text>
        </View>
      )}

      {infoMsg && (
        <View style={styles.infoBox}>
          <Text style={styles.infoText}>{infoMsg}</Text>
          {demoOtp && (
            <Pressable onPress={() => setOtp(demoOtp)} style={styles.autofillBtn}>
              <Text style={styles.autofillText}>
                Demo OTP: {demoOtp} (Tap to Autofill)
              </Text>
            </Pressable>
          )}
        </View>
      )}

      {step === "phone" ? (
        <View style={{ marginTop: 14 }}>
          <PrimaryButton
            label="Send Verification OTP"
            loadingLabel="Sending OTP..."
            loading={loading}
            disabled={loading}
            onPress={handleRequestOtp}
          />
        </View>
      ) : (
        <View style={{ marginTop: 12 }}>
          <Text style={styles.fieldLabel}>Enter 6-Digit OTP *</Text>
          <TextInput
            style={styles.input}
            value={otp}
            onChangeText={setOtp}
            placeholder="6-digit OTP"
            placeholderTextColor={colors.textMuted}
            keyboardType="number-pad"
            maxLength={6}
            editable={!loading}
          />
          <View style={{ marginTop: 12 }}>
            <PrimaryButton
              label="Verify OTP & Continue"
              loadingLabel="Verifying..."
              loading={loading}
              disabled={loading}
              onPress={handleVerifyOtp}
            />
          </View>
          <View style={styles.otpLinks}>
            <Pressable
              onPress={() => {
                setStep("phone");
                setOtp("");
                setDemoOtp(null);
              }}
            >
              <Text style={styles.linkText}>Change Number</Text>
            </Pressable>
            <Pressable onPress={handleRequestOtp}>
              <Text style={styles.linkText}>Resend OTP</Text>
            </Pressable>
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
    padding: 18,
    marginBottom: 16,
    ...cardShadow,
  },
  title: {
    fontSize: 18,
    fontWeight: "800",
    color: colors.text,
  },
  subtitle: {
    fontSize: 13,
    color: colors.textMuted,
    marginTop: 6,
    marginBottom: 14,
    lineHeight: 19,
  },
  presetRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 8,
    marginBottom: 12,
  },
  presetChip: {
    backgroundColor: colors.surfaceAlt,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 999,
    paddingHorizontal: 10,
    paddingVertical: 6,
  },
  presetText: {
    fontSize: 11,
    fontWeight: "600",
    color: colors.accent,
  },
  fieldLabel: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textMuted,
    marginTop: 10,
    marginBottom: 5,
  },
  input: {
    backgroundColor: colors.bg,
    borderWidth: 1.5,
    borderColor: colors.border,
    borderRadius: 12,
    paddingHorizontal: 12,
    paddingVertical: 11,
    color: colors.text,
    fontSize: 15,
  },
  pillRow: {
    flexDirection: "row",
    gap: 8,
  },
  miniPill: {
    flex: 1,
    backgroundColor: colors.bg,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 10,
    paddingVertical: 10,
    alignItems: "center",
  },
  miniPillActive: {
    backgroundColor: colors.accentDark,
    borderColor: colors.accent,
  },
  miniPillText: {
    fontSize: 13,
    fontWeight: "700",
    color: colors.textMuted,
  },
  miniPillTextActive: {
    color: colors.text,
  },
  errorBox: {
    marginTop: 12,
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
  infoBox: {
    marginTop: 12,
    backgroundColor: colors.successBg,
    borderWidth: 1,
    borderColor: colors.accentDark,
    borderRadius: 10,
    padding: 10,
  },
  infoText: {
    fontSize: 12,
    color: colors.success,
  },
  autofillBtn: {
    marginTop: 8,
    backgroundColor: colors.accent,
    borderRadius: 8,
    paddingVertical: 7,
    paddingHorizontal: 10,
    alignSelf: "flex-start",
  },
  autofillText: {
    fontSize: 12,
    fontWeight: "800",
    color: colors.accentText,
  },
  otpLinks: {
    flexDirection: "row",
    justifyContent: "space-between",
    marginTop: 12,
  },
  linkText: {
    fontSize: 13,
    fontWeight: "700",
    color: colors.accent,
  },
});
