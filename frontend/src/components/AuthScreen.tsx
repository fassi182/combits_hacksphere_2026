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
import { PrimaryButton, SegmentedTabs } from "./CommonUI";

export type AuthSuccessPayload = {
  token: string;
  user: UserAccount;
  customer: Customer | null;
  ownedStores: StoreInfo[];
};

type AuthMode = "login" | "register";

export function AuthScreen({
  apiUrl,
  onAuthenticated,
  onStatusChange,
}: {
  apiUrl: string;
  onAuthenticated: (auth: AuthSuccessPayload) => void;
  onStatusChange: (status: "online" | "offline") => void;
}) {
  const [mode, setMode] = useState<AuthMode>("login");

  const [phone, setPhone] = useState("+92-315-5237318");
  const [name, setName] = useState("Fassi Store Owner");
  const [customerType, setCustomerType] = useState<"household" | "wholesale">("household");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");

  const [regStep, setRegStep] = useState<"form" | "otp">("form");
  const [otp, setOtp] = useState("");
  const [demoOtp, setDemoOtp] = useState<string | null>(null);
  const [infoMsg, setInfoMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const switchMode = (next: AuthMode) => {
    setMode(next);
    setRegStep("form");
    setOtp("");
    setDemoOtp(null);
    setInfoMsg(null);
    setErrorMsg(null);
  };

  const handlePasswordLogin = async () => {
    setErrorMsg(null);
    setInfoMsg(null);
    const check = validatePhoneInput(phone);
    if (!check.valid) {
      setErrorMsg(check.error || "Invalid mobile number");
      return;
    }
    if (password.length < 6) {
      setErrorMsg("Password must be at least 6 characters");
      return;
    }
    setLoading(true);
    try {
      const res = await apiFetchJson<any>(`${apiUrl}/api/v1/auth/login`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          phone: phone.trim(),
          password,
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
      const msg = err instanceof Error ? err.message : "Login failed";
      if (!msg.toLowerCase().includes("password") && !msg.toLowerCase().includes("account")) {
        onStatusChange("offline");
      } else {
        onStatusChange("online");
      }
      setErrorMsg(msg);
    } finally {
      setLoading(false);
    }
  };

  const handleRequestOtp = async () => {
    setErrorMsg(null);
    setInfoMsg(null);
    const check = validatePhoneInput(phone);
    if (!check.valid) {
      setErrorMsg(check.error || "Invalid mobile number");
      return;
    }
    if (password.length < 6) {
      setErrorMsg("Set a password of at least 6 characters");
      return;
    }
    if (password !== confirmPassword) {
      setErrorMsg("Password and Confirm Password do not match");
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
      setRegStep("otp");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not send WhatsApp OTP");
    } finally {
      setLoading(false);
    }
  };

  const handleVerifyOtpAndRegister = async () => {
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
          password,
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
      <SegmentedTabs
        value={mode}
        onChange={switchMode}
        options={[
          { key: "login", label: "Sign In (Password)" },
          { key: "register", label: "Register / Set Password (OTP)" },
        ]}
      />

      <Text style={[styles.title, { marginTop: 14 }]}>
        {mode === "login"
          ? "Sign In with Mobile Number & Password"
          : "Register with WhatsApp OTP & Set Password"}
      </Text>
      <Text style={styles.subtitle}>
        {mode === "login"
          ? "Enter your registered mobile number and password to access customer ordering or your store dashboard."
          : "Only WhatsApp-enabled numbers can register. Verify your number with OTP and set your password for future logins."}
      </Text>

      {/* Quick Presets */}
      <View style={styles.presetRow}>
        <Pressable
          onPress={() => {
            setPhone("+92-315-5237318");
            setName("Fassi Store Owner");
            setCustomerType("wholesale");
            setRegStep("form");
            setErrorMsg(null);
          }}
          style={styles.presetChip}
        >
          <Text style={styles.presetText}>Owner (+92-315-5237318)</Text>
        </Pressable>
        <Pressable
          onPress={() => {
            setPhone("+92-300-5550192");
            setName("Tariq Mahmood");
            setCustomerType("household");
            setRegStep("form");
            setErrorMsg(null);
          }}
          style={styles.presetChip}
        >
          <Text style={styles.presetText}>Tariq (+92-300-5550192)</Text>
        </Pressable>
        {mode === "register" && (
          <Pressable
            onPress={() => {
              setPhone("03991234567");
              setName("No WhatsApp User");
              setRegStep("form");
              setErrorMsg(null);
            }}
            style={[styles.presetChip, { borderColor: colors.danger }]}
          >
            <Text style={[styles.presetText, { color: colors.danger }]}>
              Test Non-WhatsApp (0399...)
            </Text>
          </Pressable>
        )}
      </View>

      <Text style={styles.fieldLabel}>Mobile Number *</Text>
      <TextInput
        style={styles.input}
        value={phone}
        onChangeText={setPhone}
        placeholder="03005550192 or +92-300-5550192"
        placeholderTextColor={colors.textMuted}
        keyboardType="phone-pad"
        editable={!(mode === "register" && regStep === "otp") && !loading}
      />

      {/* Accepted Mobile Number Format Guide */}
      <View style={styles.formatBox}>
        <Text style={styles.formatTitle}>Accepted Mobile Number Formats:</Text>
        <Text style={styles.formatItem}>• Pakistan Local: 03005550192 or 0300-5550192 (11 digits starting with 03)</Text>
        <Text style={styles.formatItem}>• Pakistan Intl: +923005550192 or +92-300-5550192</Text>
        <Text style={styles.formatItem}>• International E.164: +&lt;country&gt;&lt;number&gt; (10–15 digits, e.g. +447911123456)</Text>
      </View>

      {mode === "register" && regStep === "form" && (
        <>
          <Text style={styles.fieldLabel}>Full Name *</Text>
          <TextInput
            style={styles.input}
            value={name}
            onChangeText={setName}
            placeholder="Your full name"
            placeholderTextColor={colors.textMuted}
            editable={!loading}
          />

          <Text style={styles.fieldLabel}>Account Type</Text>
          <View style={styles.pillRow}>
            {(["household", "wholesale"] as const).map((t) => (
              <Pressable
                key={t}
                disabled={loading}
                onPress={() => setCustomerType(t)}
                style={[styles.miniPill, customerType === t && styles.miniPillActive]}
              >
                <Text style={[styles.miniPillText, customerType === t && styles.miniPillTextActive]}>
                  {t === "household" ? "Household" : "Wholesale"}
                </Text>
              </Pressable>
            ))}
          </View>
        </>
      )}

      {!(mode === "register" && regStep === "otp") && (
        <>
          <Text style={styles.fieldLabel}>
            {mode === "login" ? "Password *" : "Set Password (min 6 chars) *"}
          </Text>
          <TextInput
            style={styles.input}
            value={password}
            onChangeText={setPassword}
            placeholder="Enter password"
            placeholderTextColor={colors.textMuted}
            secureTextEntry
            editable={!loading}
          />
        </>
      )}

      {mode === "register" && regStep === "form" && (
        <>
          <Text style={styles.fieldLabel}>Confirm Password *</Text>
          <TextInput
            style={styles.input}
            value={confirmPassword}
            onChangeText={setConfirmPassword}
            placeholder="Re-enter password"
            placeholderTextColor={colors.textMuted}
            secureTextEntry
            editable={!loading}
          />
        </>
      )}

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
              <Text style={styles.autofillText}>Demo WhatsApp OTP: {demoOtp} (Tap to Autofill)</Text>
            </Pressable>
          )}
        </View>
      )}

      {mode === "login" ? (
        <View style={{ marginTop: 14 }}>
          <PrimaryButton
            label="Sign In"
            loadingLabel="Signing In..."
            loading={loading}
            disabled={loading}
            onPress={handlePasswordLogin}
          />
          <Pressable
            onPress={() => switchMode("register")}
            style={{ marginTop: 12, alignItems: "center" }}
          >
            <Text style={styles.linkText}>
              New user or forgot password? Register / Set Password via WhatsApp OTP
            </Text>
          </Pressable>
        </View>
      ) : regStep === "form" ? (
        <View style={{ marginTop: 14 }}>
          <PrimaryButton
            label="Send WhatsApp OTP"
            loadingLabel="Checking WhatsApp & Sending OTP..."
            loading={loading}
            disabled={loading}
            onPress={handleRequestOtp}
          />
        </View>
      ) : (
        <View style={{ marginTop: 12 }}>
          <Text style={styles.fieldLabel}>Enter 6-Digit WhatsApp OTP *</Text>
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
              label="Verify OTP & Create Account"
              loadingLabel="Verifying..."
              loading={loading}
              disabled={loading}
              onPress={handleVerifyOtpAndRegister}
            />
          </View>
          <View style={styles.otpLinks}>
            <Pressable
              onPress={() => {
                setRegStep("form");
                setOtp("");
                setDemoOtp(null);
              }}
            >
              <Text style={styles.linkText}>Edit Details</Text>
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
    marginBottom: 12,
    lineHeight: 19,
  },
  presetRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 8,
    marginBottom: 8,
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
  formatBox: {
    marginTop: 8,
    backgroundColor: colors.bg,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 10,
    padding: 10,
  },
  formatTitle: {
    fontSize: 11,
    fontWeight: "700",
    color: colors.accent,
    marginBottom: 4,
  },
  formatItem: {
    fontSize: 11,
    color: colors.textMuted,
    lineHeight: 16,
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
    fontSize: 12,
    fontWeight: "700",
    color: colors.accent,
    textAlign: "center",
  },
});
