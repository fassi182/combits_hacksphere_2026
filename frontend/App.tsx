import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  Animated,
  Easing,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  SafeAreaView,
  ScrollView,
  StatusBar,
  StyleSheet,
  Text,
  View,
} from "react-native";
import {
  Backend,
  CLOUD_API_URL,
  LOCAL_API_URL,
  Status,
  StoreInfo,
  cardShadow,
  colors,
} from "./src/theme";
import { AuthScreen, AuthSuccessPayload } from "./src/components/AuthScreen";
import { BackendSwitch, SegmentedTabs, StatusPill } from "./src/components/CommonUI";
import { CustomerChatView } from "./src/components/CustomerChatView";
import { OwnerDashboardView } from "./src/components/OwnerDashboardView";
import { StoreSetupView } from "./src/components/StoreSetupView";

const APP_TITLE = "Kiryana AI Store Operations";
const APP_SUBTITLE = "OTP Auth · Multi-Store · Multi-Input Ordering · Owner Control";

type WorkspaceRole = "hub" | "customer" | "owner" | "add_store";

export default function App() {
  const [backend, setBackend] = useState<Backend>("local");
  const [status, setStatus] = useState<Status>("idle");
  const [auth, setAuth] = useState<AuthSuccessPayload | null>(null);
  const [role, setRole] = useState<WorkspaceRole>("hub");
  const [selectedOwnerStoreId, setSelectedOwnerStoreId] = useState<string>("STORE-001");
  const [refreshSignal, setRefreshSignal] = useState(0);

  const API_URL = backend === "cloud" ? CLOUD_API_URL : LOCAL_API_URL;

  const intro = useRef(new Animated.Value(0)).current;
  useEffect(() => {
    Animated.timing(intro, {
      toValue: 1,
      duration: 500,
      easing: Easing.out(Easing.cubic),
      useNativeDriver: true,
    }).start();
  }, [intro]);

  const handleBackendChange = useCallback((next: Backend) => {
    setBackend(next);
    setStatus("idle");
    setRefreshSignal((s) => s + 1);
  }, []);

  const handleOrderActivity = useCallback(() => {
    setRefreshSignal((s) => s + 1);
  }, []);

  const handleAuthenticated = useCallback((payload: AuthSuccessPayload) => {
    setAuth(payload);
    if (payload.ownedStores?.length > 0) {
      setSelectedOwnerStoreId(payload.ownedStores[0].store_id);
    } else {
      setSelectedOwnerStoreId("STORE-001");
    }
    setRole("hub");
  }, []);

  const handleStoreCreated = useCallback((store: StoreInfo) => {
    setAuth((prev) =>
      prev
        ? { ...prev, ownedStores: [store, ...(prev.ownedStores || [])] }
        : prev
    );
    setSelectedOwnerStoreId(store.store_id);
    setRefreshSignal((s) => s + 1);
    setRole("owner");
  }, []);

  const handleLogout = useCallback(() => {
    setAuth(null);
    setRole("hub");
  }, []);

  return (
    <SafeAreaView style={styles.safe}>
      <StatusBar barStyle="light-content" />

      <KeyboardAvoidingView
        style={styles.flex}
        behavior={Platform.OS === "ios" ? "padding" : undefined}
      >
        <ScrollView
          contentContainerStyle={styles.container}
          keyboardShouldPersistTaps="handled"
          showsVerticalScrollIndicator={false}
        >
          <Animated.View
            style={{
              opacity: intro,
              transform: [
                {
                  translateY: intro.interpolate({
                    inputRange: [0, 1],
                    outputRange: [20, 0],
                  }),
                },
              ],
            }}
          >
            {/* Header */}
            <View style={styles.header}>
              <View style={styles.logo}>
                <Text style={styles.logoText}>K</Text>
              </View>
              <Text style={styles.title}>{APP_TITLE}</Text>
              <Text style={styles.subtitle}>{APP_SUBTITLE}</Text>
            </View>

            {/* Backend Environment & Session Bar */}
            <View style={styles.card}>
              <View style={styles.cardHeader}>
                <Text style={styles.label}>Backend Environment</Text>
                <StatusPill status={status} />
              </View>

              <BackendSwitch value={backend} onChange={handleBackendChange} />
              <Text style={styles.backendUrl} numberOfLines={1}>
                {API_URL}
              </Text>

              {auth && (
                <View style={styles.roleWrap}>
                  <View style={styles.userRow}>
                    <View>
                      <Text style={styles.userName}>{auth.user.name}</Text>
                      <Text style={styles.userPhone}>{auth.user.phone} (OTP Verified)</Text>
                    </View>
                    <Pressable onPress={handleLogout} style={styles.logoutBtn}>
                      <Text style={styles.logoutText}>Sign Out</Text>
                    </Pressable>
                  </View>

                  <SegmentedTabs
                    value={role === "add_store" ? "owner" : role}
                    onChange={(next) => setRole(next)}
                    options={[
                      { key: "hub", label: "Choose Role" },
                      { key: "customer", label: "Customer" },
                      { key: "owner", label: "Store Owner" },
                    ]}
                  />
                </View>
              )}
            </View>

            {/* Main View */}
            {!auth ? (
              <AuthScreen
                apiUrl={API_URL}
                onAuthenticated={handleAuthenticated}
                onStatusChange={setStatus}
              />
            ) : role === "hub" ? (
              <View style={styles.card}>
                <Text style={styles.hubTitle}>Welcome, {auth.user.name}!</Text>
                <Text style={styles.hubSub}>
                  Choose how you want to use the system right now:
                </Text>

                <Pressable
                  onPress={() => setRole("customer")}
                  style={styles.hubOptionCard}
                >
                  <Text style={styles.hubOptionTitle}>Use as Customer</Text>
                  <Text style={styles.hubOptionDesc}>
                    Browse all registered stores, check live stock, place orders by text, voice note,
                    or handwritten list photo, and view your order history & WhatsApp confirmations.
                  </Text>
                </Pressable>

                <Pressable
                  onPress={() => setRole("add_store")}
                  style={styles.hubOptionCard}
                >
                  <Text style={styles.hubOptionTitle}>+ Add Your Store</Text>
                  <Text style={styles.hubOptionDesc}>
                    Register a kiryana or wholesale store with store name, location, phone, and
                    current stock items & quantities.
                  </Text>
                </Pressable>

                <Pressable
                  onPress={() => setRole("owner")}
                  style={[styles.hubOptionCard, { borderColor: colors.accentDark }]}
                >
                  <Text style={styles.hubOptionTitle}>Open Store Owner Dashboard</Text>
                  <Text style={styles.hubOptionDesc}>
                    View live orders, resolve high-risk decisions, manage inventory, export PDF
                    invoices (English/Urdu) & CSV ledgers, and inspect AI trace logs.
                  </Text>
                </Pressable>
              </View>
            ) : role === "add_store" ? (
              <StoreSetupView
                apiUrl={API_URL}
                authToken={auth.token}
                defaultPhone={auth.user.phone}
                onStoreCreated={handleStoreCreated}
                onCancel={() => setRole("owner")}
              />
            ) : role === "customer" ? (
              <CustomerChatView
                apiUrl={API_URL}
                loggedInUser={auth.user}
                loggedInCustomer={auth.customer}
                refreshSignal={refreshSignal}
                onStatusChange={setStatus}
                onOrderActivity={handleOrderActivity}
              />
            ) : (
              <OwnerDashboardView
                apiUrl={API_URL}
                selectedStoreId={selectedOwnerStoreId}
                onSelectStoreId={setSelectedOwnerStoreId}
                onAddStorePress={() => setRole("add_store")}
                refreshSignal={refreshSignal}
                onStatusChange={setStatus}
              />
            )}
          </Animated.View>
        </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  flex: { flex: 1 },
  safe: {
    flex: 1,
    backgroundColor: colors.bg,
  },
  container: {
    flexGrow: 1,
    padding: 20,
    paddingTop: Platform.OS === "android" ? 36 : 20,
    paddingBottom: 48,
    width: "100%",
    maxWidth: 740,
    alignSelf: "center",
  },
  header: {
    alignItems: "center",
    marginBottom: 20,
    marginTop: 6,
  },
  logo: {
    width: 56,
    height: 56,
    borderRadius: 18,
    backgroundColor: colors.accent,
    alignItems: "center",
    justifyContent: "center",
    marginBottom: 12,
    ...cardShadow,
  },
  logoText: {
    fontSize: 26,
    fontWeight: "800",
    color: colors.accentText,
  },
  title: {
    fontSize: 24,
    fontWeight: "800",
    color: colors.text,
    textAlign: "center",
    letterSpacing: 0.2,
  },
  subtitle: {
    marginTop: 5,
    fontSize: 13,
    color: colors.textMuted,
    textAlign: "center",
  },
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
  backendUrl: {
    marginTop: 10,
    fontSize: 12,
    color: colors.textMuted,
  },
  roleWrap: {
    marginTop: 14,
    paddingTop: 12,
    borderTopWidth: 1,
    borderTopColor: colors.border,
  },
  userRow: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    marginBottom: 10,
  },
  userName: {
    fontSize: 14,
    fontWeight: "800",
    color: colors.text,
  },
  userPhone: {
    fontSize: 12,
    color: colors.accent,
  },
  logoutBtn: {
    backgroundColor: colors.surfaceAlt,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 8,
    paddingHorizontal: 10,
    paddingVertical: 6,
  },
  logoutText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.danger,
  },
  hubTitle: {
    fontSize: 18,
    fontWeight: "800",
    color: colors.text,
  },
  hubSub: {
    fontSize: 13,
    color: colors.textMuted,
    marginTop: 4,
    marginBottom: 14,
  },
  hubOptionCard: {
    backgroundColor: colors.bg,
    borderWidth: 1.5,
    borderColor: colors.border,
    borderRadius: 14,
    padding: 14,
    marginBottom: 10,
  },
  hubOptionTitle: {
    fontSize: 15,
    fontWeight: "800",
    color: colors.accent,
    marginBottom: 4,
  },
  hubOptionDesc: {
    fontSize: 12,
    color: colors.textMuted,
    lineHeight: 18,
  },
});
