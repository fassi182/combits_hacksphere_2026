import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  Animated,
  Easing,
  Image,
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
import { CLOUD_API_URL, Status, StoreInfo } from "./src/theme";
import { AuthScreen, AuthSuccessPayload } from "./src/components/AuthScreen";
import { StatusPill } from "./src/components/CommonUI";
import { CustomerChatView } from "./src/components/CustomerChatView";
import { OwnerDashboardView } from "./src/components/OwnerDashboardView";
import { StoreSetupView } from "./src/components/StoreSetupView";

// Cloud (Render) backend only.
const API_URL = CLOUD_API_URL;

type WorkspaceRole = "hub" | "customer" | "owner" | "add_store";

/* ---------- Light store palette (shell only) ---------- */
const L = {
  bg: "#F5F8F3",
  surface: "#FFFFFF",
  ink: "#14201A",
  muted: "#6B7A70",
  line: "#E3EAE1",
  green: "#16A34A",
  greenDark: "#166534",
  greenSoft: "#E3F5E8",
  orange: "#FF8A1F",
  orangeSoft: "#FFF0DE",
  blueSoft: "#E4EFFD",
  shadow: "#1B3A26",
};

/* ---------- Store images (swap for your own any time) ---------- */
const IMG = {
  hero: "https://images.unsplash.com/photo-1542838132-92c53300491e?auto=format&fit=crop&w=1000&q=70",
  login:
    "https://images.unsplash.com/photo-1488459716781-31db52582fe9?auto=format&fit=crop&w=1000&q=70",
};

const FONT = Platform.select({
  ios: "Avenir Next",
  android: "sans-serif",
  default: "System",
}) as string;
const FONT_BOLD = Platform.select({
  ios: "Avenir Next",
  android: "sans-serif-medium",
  default: "System",
}) as string;

/** Pressable that gently shrinks when touched. */
function Tap({
  onPress,
  style,
  children,
}: {
  onPress: () => void;
  style?: any;
  children: React.ReactNode;
}) {
  const scale = useRef(new Animated.Value(1)).current;
  const to = (v: number) =>
    Animated.spring(scale, {
      toValue: v,
      useNativeDriver: true,
      speed: 40,
      bounciness: 6,
    }).start();
  return (
    <Pressable
      onPress={onPress}
      onPressIn={() => to(0.95)}
      onPressOut={() => to(1)}
    >
      <Animated.View style={[style, { transform: [{ scale }] }]}>
        {children}
      </Animated.View>
    </Pressable>
  );
}

/** Photo banner with a green fallback if the image can't load. */
function Banner({
  uri,
  height,
  emoji,
  children,
}: {
  uri: string;
  height: number;
  emoji: string;
  children?: React.ReactNode;
}) {
  const [failed, setFailed] = useState(false);
  return (
    <View style={[styles.banner, { height }]}>
      {failed ? (
        <Text style={styles.bannerEmoji}>{emoji}</Text>
      ) : (
        <Image
          source={{ uri }}
          style={StyleSheet.absoluteFillObject}
          resizeMode="cover"
          onError={() => setFailed(true)}
        />
      )}
      <View style={styles.bannerShade} />
      <View style={styles.bannerContent}>{children}</View>
    </View>
  );
}

const CATEGORIES = [
  { icon: "🥬", label: "Veg", bg: L.greenSoft },
  { icon: "🍎", label: "Fruit", bg: "#FDE7E7" },
  { icon: "🥛", label: "Dairy", bg: L.blueSoft },
  { icon: "🍞", label: "Bakery", bg: L.orangeSoft },
  { icon: "🥩", label: "Meat", bg: "#FBE4EC" },
  { icon: "🧴", label: "Home", bg: "#EEE9FB" },
];

const TABS: { key: WorkspaceRole; icon: string; label: string }[] = [
  { key: "hub", icon: "🏠", label: "Home" },
  { key: "customer", icon: "🛒", label: "Shop" },
  { key: "owner", icon: "🏪", label: "Store" },
];

export default function App() {
  const [status, setStatus] = useState<Status>("idle");
  const [auth, setAuth] = useState<AuthSuccessPayload | null>(null);
  const [role, setRole] = useState<WorkspaceRole>("hub");
  const [selectedOwnerStoreId, setSelectedOwnerStoreId] =
    useState<string>("STORE-001");
  const [refreshSignal, setRefreshSignal] = useState(0);

  const intro = useRef(new Animated.Value(0)).current;
  useEffect(() => {
    Animated.timing(intro, {
      toValue: 1,
      duration: 450,
      easing: Easing.out(Easing.cubic),
      useNativeDriver: true,
    }).start();
  }, [intro]);

  // Soft fade each time the screen changes.
  const swap = useRef(new Animated.Value(1)).current;
  useEffect(() => {
    swap.setValue(0);
    Animated.timing(swap, {
      toValue: 1,
      duration: 260,
      easing: Easing.out(Easing.quad),
      useNativeDriver: true,
    }).start();
  }, [role, !!auth, swap]);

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

  const activeTab = role === "add_store" ? "owner" : role;
  const firstName = auth?.user.name?.split(" ")[0] ?? "";

  return (
    <SafeAreaView style={styles.safe}>
      <StatusBar barStyle="dark-content" backgroundColor={L.bg} />

      {/* Top bar */}
      <View style={styles.topBar}>
        <View style={styles.brand}>
          <View style={styles.logo}>
            <Text style={styles.logoText}>🛍️</Text>
          </View>
          <Text style={styles.brandName}>Kiryana</Text>
        </View>
        <View style={styles.topRight}>
          <StatusPill status={status} />
          {auth && (
            <Tap onPress={handleLogout} style={styles.avatar}>
              <Text style={styles.avatarText}>
                {firstName.charAt(0).toUpperCase() || "U"}
              </Text>
            </Tap>
          )}
        </View>
      </View>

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
              opacity: Animated.multiply(intro, swap),
              transform: [
                {
                  translateY: swap.interpolate({
                    inputRange: [0, 1],
                    outputRange: [12, 0],
                  }),
                },
              ],
            }}
          >
            {!auth ? (
              <>
                <Banner uri={IMG.login} height={170} emoji="🥬🍞🥛">
                  <Text style={styles.bannerTitle}>Fresh. Fast.</Text>
                  <Text style={styles.bannerIcons}>🥕 🍎 🥛 🍞</Text>
                </Banner>
                <AuthScreen
                  apiUrl={API_URL}
                  onAuthenticated={handleAuthenticated}
                  onStatusChange={setStatus}
                />
              </>
            ) : role === "hub" ? (
              <>
                <Banner uri={IMG.hero} height={180} emoji="🛒">
                  <Text style={styles.bannerTitle}>Hi {firstName} 👋</Text>
                  <Text style={styles.bannerIcons}>🛒 🥦 🍊 🧃</Text>
                </Banner>

                {/* Categories */}
                <ScrollView
                  horizontal
                  showsHorizontalScrollIndicator={false}
                  contentContainerStyle={styles.catRow}
                >
                  {CATEGORIES.map((c) => (
                    <Tap
                      key={c.label}
                      onPress={() => setRole("customer")}
                      style={styles.cat}
                    >
                      <View style={[styles.catCircle, { backgroundColor: c.bg }]}>
                        <Text style={styles.catIcon}>{c.icon}</Text>
                      </View>
                      <Text style={styles.catLabel}>{c.label}</Text>
                    </Tap>
                  ))}
                </ScrollView>

                {/* Main actions */}
                <View style={styles.row}>
                  <Tap
                    onPress={() => setRole("customer")}
                    style={[styles.action, { backgroundColor: L.orangeSoft }]}
                  >
                    <Text style={styles.actionIcon}>🛒</Text>
                    <Text style={styles.actionLabel}>Shop</Text>
                  </Tap>
                  <Tap
                    onPress={() => setRole("owner")}
                    style={[styles.action, { backgroundColor: L.greenSoft }]}
                  >
                    <Text style={styles.actionIcon}>🏪</Text>
                    <Text style={styles.actionLabel}>My Store</Text>
                  </Tap>
                  <Tap
                    onPress={() => setRole("add_store")}
                    style={[styles.action, { backgroundColor: L.blueSoft }]}
                  >
                    <Text style={styles.actionIcon}>➕</Text>
                    <Text style={styles.actionLabel}>Add</Text>
                  </Tap>
                </View>

                {/* Order methods, icons only */}
                <View style={styles.methods}>
                  {["✍️", "🎤", "📷"].map((m) => (
                    <Tap
                      key={m}
                      onPress={() => setRole("customer")}
                      style={styles.method}
                    >
                      <Text style={styles.methodIcon}>{m}</Text>
                    </Tap>
                  ))}
                </View>
              </>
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

      {/* Bottom tab bar */}
      {auth && (
        <View style={styles.tabBar}>
          {TABS.map((t) => {
            const active = activeTab === t.key;
            return (
              <Pressable
                key={t.key}
                onPress={() => setRole(t.key)}
                style={[styles.tab, active && styles.tabActive]}
              >
                <Text style={[styles.tabIcon, !active && { opacity: 0.55 }]}>
                  {t.icon}
                </Text>
                {active && <Text style={styles.tabLabel}>{t.label}</Text>}
              </Pressable>
            );
          })}
        </View>
      )}
    </SafeAreaView>
  );
}

const softShadow = {
  shadowColor: L.shadow,
  shadowOpacity: 0.08,
  shadowRadius: 10,
  shadowOffset: { width: 0, height: 4 },
  elevation: 3,
};

const styles = StyleSheet.create({
  flex: { flex: 1 },
  safe: { flex: 1, backgroundColor: L.bg },

  // Top bar
  topBar: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    paddingHorizontal: 18,
    paddingTop: Platform.OS === "android" ? 36 : 10,
    paddingBottom: 10,
    width: "100%",
    maxWidth: 740,
    alignSelf: "center",
  },
  brand: { flexDirection: "row", alignItems: "center" },
  logo: {
    width: 38,
    height: 38,
    borderRadius: 13,
    backgroundColor: L.green,
    alignItems: "center",
    justifyContent: "center",
    marginRight: 10,
  },
  logoText: { fontSize: 19 },
  brandName: {
    fontFamily: FONT_BOLD,
    fontSize: 21,
    fontWeight: "800",
    color: L.greenDark,
    letterSpacing: 0.3,
  },
  topRight: { flexDirection: "row", alignItems: "center", gap: 10 },
  avatar: {
    width: 36,
    height: 36,
    borderRadius: 18,
    backgroundColor: L.surface,
    borderWidth: 1.5,
    borderColor: L.green,
    alignItems: "center",
    justifyContent: "center",
  },
  avatarText: {
    fontFamily: FONT_BOLD,
    fontSize: 14,
    fontWeight: "800",
    color: L.green,
  },

  // Content
  container: {
    flexGrow: 1,
    padding: 18,
    paddingBottom: 100,
    width: "100%",
    maxWidth: 740,
    alignSelf: "center",
  },

  // Banner
  banner: {
    borderRadius: 24,
    overflow: "hidden",
    backgroundColor: L.green,
    marginBottom: 16,
    justifyContent: "flex-end",
    alignItems: "center",
    ...softShadow,
  },
  bannerEmoji: {
    position: "absolute",
    top: 24,
    alignSelf: "center",
    fontSize: 54,
  },
  bannerShade: {
    ...StyleSheet.absoluteFillObject,
    backgroundColor: "rgba(10,40,20,0.32)",
  },
  bannerContent: { padding: 16, width: "100%" },
  bannerTitle: {
    fontFamily: FONT_BOLD,
    fontSize: 28,
    fontWeight: "800",
    color: "#FFFFFF",
  },
  bannerIcons: { fontSize: 20, marginTop: 4, letterSpacing: 4 },

  // Categories
  catRow: { paddingVertical: 4, paddingRight: 8, gap: 14 },
  cat: { alignItems: "center", width: 62 },
  catCircle: {
    width: 58,
    height: 58,
    borderRadius: 29,
    alignItems: "center",
    justifyContent: "center",
  },
  catIcon: { fontSize: 28 },
  catLabel: {
    fontFamily: FONT,
    marginTop: 6,
    fontSize: 11,
    color: L.muted,
  },

  // Main actions
  row: { flexDirection: "row", gap: 12, marginTop: 14 },
  action: {
    flex: 1,
    aspectRatio: 1,
    borderRadius: 22,
    alignItems: "center",
    justifyContent: "center",
    ...softShadow,
  },
  actionIcon: { fontSize: 38 },
  actionLabel: {
    fontFamily: FONT_BOLD,
    marginTop: 8,
    fontSize: 14,
    fontWeight: "800",
    color: L.ink,
  },

  // Order methods
  methods: {
    flexDirection: "row",
    justifyContent: "center",
    gap: 14,
    marginTop: 18,
  },
  method: {
    width: 64,
    height: 64,
    borderRadius: 32,
    backgroundColor: L.surface,
    borderWidth: 1,
    borderColor: L.line,
    alignItems: "center",
    justifyContent: "center",
    ...softShadow,
  },
  methodIcon: { fontSize: 26 },

  // Bottom tab bar
  tabBar: {
    flexDirection: "row",
    justifyContent: "space-around",
    backgroundColor: L.surface,
    borderTopWidth: 1,
    borderTopColor: L.line,
    paddingTop: 8,
    paddingHorizontal: 12,
    paddingBottom: Platform.OS === "ios" ? 20 : 10,
  },
  tab: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
    paddingVertical: 8,
    paddingHorizontal: 16,
    borderRadius: 20,
    minWidth: 54,
  },
  tabActive: { backgroundColor: L.greenSoft },
  tabIcon: { fontSize: 22 },
  tabLabel: {
    fontFamily: FONT_BOLD,
    marginLeft: 6,
    fontSize: 13,
    fontWeight: "700",
    color: L.greenDark,
  },
});