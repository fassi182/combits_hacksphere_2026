import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  ActivityIndicator,
  Animated,
  Easing,
  KeyboardAvoidingView,
  LayoutChangeEvent,
  Platform,
  Pressable,
  SafeAreaView,
  ScrollView,
  StatusBar,
  StyleSheet,
  Text,
  TextInput,
  View,
} from "react-native";

/* -------------------------------------------------------------------------- */
/*  Config (same endpoints and request contract as your original code)        */
/* -------------------------------------------------------------------------- */

const LOCAL_API_URL = "http://127.0.0.1:8000";
const CLOUD_API_URL = "https://combits-hacksphere-2026.onrender.com";

const APP_TITLE = "Hackathon Integration Demo";
const APP_SUBTITLE = "React Native + FastAPI + MongoDB + Gemini";

const MAX_LENGTH = 1000; // character limit shown in the counter
const REQUEST_TIMEOUT_MS = 60000; // Render free tier can take ~50s to wake up

// Tap-to-fill suggestions. Edit freely.
const QUICK_PROMPTS = [
  "Hello",
  "What can you do?",
  "Give me a quick summary",
];

/* -------------------------------------------------------------------------- */
/*  Theme                                                                     */
/* -------------------------------------------------------------------------- */

const colors = {
  bg: "#0B1B2B", // deep navy
  surface: "#112A40",
  surfaceAlt: "#16344F",
  border: "#23496B",
  text: "#EAF4FB",
  textMuted: "#8FA9BF",
  accent: "#2DD4BF", // teal
  accentDark: "#0F766E",
  accentText: "#042F2E",
  danger: "#F87171",
  dangerBg: "#3A1F27",
  success: "#34D399",
  warning: "#FBBF24",
};

type Backend = "local" | "cloud";
type Status = "idle" | "online" | "offline";
type ResultState = {
  kind: "success" | "error";
  text: string;
  ms: number;
  backend: Backend;
};

/* -------------------------------------------------------------------------- */
/*  Small components                                                          */
/* -------------------------------------------------------------------------- */

/** Sliding two-option switch for choosing the backend. */
function BackendSwitch({
  value,
  onChange,
  disabled,
}: {
  value: Backend;
  onChange: (next: Backend) => void;
  disabled?: boolean;
}) {
  const [trackWidth, setTrackWidth] = useState(0);
  const slide = useRef(new Animated.Value(value === "local" ? 0 : 1)).current;
  const PADDING = 4;
  const segmentWidth = Math.max((trackWidth - PADDING * 2) / 2, 0);

  useEffect(() => {
    Animated.spring(slide, {
      toValue: value === "local" ? 0 : 1,
      useNativeDriver: true,
      friction: 8,
      tension: 80,
    }).start();
  }, [value, slide]);

  const onLayout = (e: LayoutChangeEvent) =>
    setTrackWidth(e.nativeEvent.layout.width);

  const translateX = slide.interpolate({
    inputRange: [0, 1],
    outputRange: [0, segmentWidth],
  });

  return (
    <View
      style={[styles.switchTrack, disabled && { opacity: 0.6 }]}
      onLayout={onLayout}
    >
      {trackWidth > 0 && (
        <Animated.View
          style={[
            styles.switchIndicator,
            { width: segmentWidth, transform: [{ translateX }] },
          ]}
        />
      )}

      {(["local", "cloud"] as Backend[]).map((option) => {
        const active = value === option;
        return (
          <Pressable
            key={option}
            style={styles.switchOption}
            disabled={disabled}
            onPress={() => onChange(option)}
            accessibilityRole="button"
            accessibilityState={{ selected: active, disabled }}
            accessibilityLabel={`Use ${option} backend`}
          >
            <Text style={[styles.switchText, active && styles.switchTextActive]}>
              {option === "local" ? "Local" : "Cloud"}
            </Text>
          </Pressable>
        );
      })}
    </View>
  );
}

/** Small coloured pill that shows the result of the last request. */
function StatusPill({ status }: { status: Status }) {
  const config = {
    idle: { color: colors.textMuted, label: "Not tested" },
    online: { color: colors.success, label: "Connected" },
    offline: { color: colors.danger, label: "Unreachable" },
  }[status];

  return (
    <View style={styles.pill}>
      <View style={[styles.pillDot, { backgroundColor: config.color }]} />
      <Text style={[styles.pillText, { color: config.color }]}>
        {config.label}
      </Text>
    </View>
  );
}

/** Three bouncing dots shown while waiting for the backend. */
function TypingDots() {
  const dots = useRef([0, 1, 2].map(() => new Animated.Value(0))).current;

  useEffect(() => {
    const loops = dots.map((dot, i) =>
      Animated.loop(
        Animated.sequence([
          Animated.delay(i * 150),
          Animated.timing(dot, {
            toValue: 1,
            duration: 350,
            easing: Easing.out(Easing.quad),
            useNativeDriver: true,
          }),
          Animated.timing(dot, {
            toValue: 0,
            duration: 350,
            easing: Easing.in(Easing.quad),
            useNativeDriver: true,
          }),
          Animated.delay((2 - i) * 150),
        ])
      )
    );
    loops.forEach((l) => l.start());
    return () => loops.forEach((l) => l.stop());
  }, [dots]);

  return (
    <View style={styles.dotsRow}>
      {dots.map((dot, i) => (
        <Animated.View
          key={i}
          style={[
            styles.dot,
            {
              opacity: dot.interpolate({
                inputRange: [0, 1],
                outputRange: [0.35, 1],
              }),
              transform: [
                {
                  translateY: dot.interpolate({
                    inputRange: [0, 1],
                    outputRange: [0, -6],
                  }),
                },
              ],
            },
          ]}
        />
      ))}
    </View>
  );
}

/** Primary button with press-scale feedback and loading state. */
function PrimaryButton({
  label,
  loadingLabel,
  loading,
  disabled,
  onPress,
}: {
  label: string;
  loadingLabel: string;
  loading: boolean;
  disabled: boolean;
  onPress: () => void;
}) {
  const scale = useRef(new Animated.Value(1)).current;

  const animateTo = (toValue: number) =>
    Animated.spring(scale, {
      toValue,
      useNativeDriver: true,
      friction: 6,
      tension: 200,
    }).start();

  return (
    <Animated.View style={{ transform: [{ scale }] }}>
      <Pressable
        onPressIn={() => animateTo(0.97)}
        onPressOut={() => animateTo(1)}
        onPress={onPress}
        disabled={disabled}
        style={[styles.button, disabled && styles.buttonDisabled]}
        accessibilityRole="button"
        accessibilityLabel={label}
        accessibilityState={{ disabled, busy: loading }}
      >
        {loading && (
          <ActivityIndicator
            size="small"
            color={colors.accentText}
            style={{ marginRight: 10 }}
          />
        )}
        <Text style={styles.buttonText}>{loading ? loadingLabel : label}</Text>
      </Pressable>
    </Animated.View>
  );
}

/** Animated card that shows the backend reply or an error. */
function ResultCard({ result }: { result: ResultState }) {
  const progress = useRef(new Animated.Value(0)).current;

  useEffect(() => {
    progress.setValue(0);
    Animated.timing(progress, {
      toValue: 1,
      duration: 380,
      easing: Easing.out(Easing.cubic),
      useNativeDriver: true,
    }).start();
  }, [result, progress]);

  const isError = result.kind === "error";

  return (
    <Animated.View
      style={[
        styles.resultCard,
        isError && styles.resultCardError,
        {
          opacity: progress,
          transform: [
            {
              translateY: progress.interpolate({
                inputRange: [0, 1],
                outputRange: [16, 0],
              }),
            },
          ],
        },
      ]}
    >
      <View style={styles.resultHeader}>
        <Text
          style={[styles.resultTitle, isError && { color: colors.danger }]}
        >
          {isError ? "Something went wrong" : "Response"}
        </Text>
        <Text style={styles.resultMeta}>
          {result.backend === "cloud" ? "Cloud" : "Local"} · {result.ms} ms
        </Text>
      </View>

      <Text style={styles.resultText} selectable>
        {result.text}
      </Text>
    </Animated.View>
  );
}

/* -------------------------------------------------------------------------- */
/*  Main screen                                                               */
/* -------------------------------------------------------------------------- */

export default function App() {
  const [message, setMessage] = useState("");
  const [result, setResult] = useState<ResultState | null>(null);
  const [loading, setLoading] = useState(false);
  const [focused, setFocused] = useState(false);

  // Default backend: Local
  const [backend, setBackend] = useState<Backend>("local");
  const [status, setStatus] = useState<Status>("idle");

  const useCloud = backend === "cloud";
  const API_URL = useCloud ? CLOUD_API_URL : LOCAL_API_URL;

  const scrollRef = useRef<ScrollView>(null);

  // One-time entrance animation for the whole screen.
  const intro = useRef(new Animated.Value(0)).current;
  useEffect(() => {
    Animated.timing(intro, {
      toValue: 1,
      duration: 600,
      easing: Easing.out(Easing.cubic),
      useNativeDriver: true,
    }).start();
  }, [intro]);

  const handleBackendChange = useCallback((next: Backend) => {
    setBackend(next);
    setResult(null);
    setStatus("idle");
  }, []);

  const sendMessage = async () => {
    const trimmed = message.trim();
    if (!trimmed || loading) return;

    setLoading(true);
    setResult(null);

    const startedAt = Date.now();
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);

    try {
      const res = await fetch(`${API_URL}/api/v1/message`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ message: trimmed }),
        signal: controller.signal,
      });

      // The server may return a non-JSON body (e.g. a 502 page while waking up).
      let data: any = null;
      try {
        data = await res.json();
      } catch {
        data = null;
      }

      if (!res.ok) {
        throw new Error(
          (data && data.detail) || `Request failed (HTTP ${res.status})`
        );
      }

      setStatus("online");
      setResult({
        kind: "success",
        text: data?.reply ?? "The server replied without a message.",
        ms: Date.now() - startedAt,
        backend,
      });
    } catch (error) {
      let text = "Could not connect to backend";
      if (error instanceof Error) {
        text =
          error.name === "AbortError"
            ? `No reply after ${REQUEST_TIMEOUT_MS / 1000}s. The server may still be waking up, so try again in a moment.`
            : error.message;
      }
      setStatus("offline");
      setResult({
        kind: "error",
        text,
        ms: Date.now() - startedAt,
        backend,
      });
    } finally {
      clearTimeout(timeoutId);
      setLoading(false);
      setTimeout(() => scrollRef.current?.scrollToEnd({ animated: true }), 100);
    }
  };

  const canSend = message.trim().length > 0 && !loading;

  return (
    <SafeAreaView style={styles.safe}>
      <StatusBar barStyle="light-content" backgroundColor={colors.bg} />

      <KeyboardAvoidingView
        style={styles.flex}
        behavior={Platform.OS === "ios" ? "padding" : undefined}
      >
        <ScrollView
          ref={scrollRef}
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
                    outputRange: [24, 0],
                  }),
                },
              ],
            }}
          >
            {/* Header */}
            <View style={styles.header}>
              <View style={styles.logo}>
                <Text style={styles.logoText}>H</Text>
              </View>
              <Text style={styles.title}>{APP_TITLE}</Text>
              <Text style={styles.subtitle}>{APP_SUBTITLE}</Text>
            </View>

            {/* Backend selection */}
            <View style={styles.card}>
              <View style={styles.cardHeader}>
                <Text style={styles.label}>Backend</Text>
                <StatusPill status={status} />
              </View>

              <BackendSwitch
                value={backend}
                onChange={handleBackendChange}
                disabled={loading}
              />

              <Text style={styles.backendUrl} numberOfLines={1}>
                {API_URL}
              </Text>
            </View>

            {/* Message input */}
            <View style={styles.card}>
              <View style={styles.cardHeader}>
                <Text style={styles.label}>Your message</Text>
                {message.length > 0 && !loading && (
                  <Pressable
                    onPress={() => setMessage("")}
                    hitSlop={10}
                    accessibilityRole="button"
                    accessibilityLabel="Clear message"
                  >
                    <Text style={styles.clearText}>Clear</Text>
                  </Pressable>
                )}
              </View>

              <TextInput
                style={[styles.input, focused && styles.inputFocused]}
                placeholder="Type something..."
                placeholderTextColor={colors.textMuted}
                value={message}
                onChangeText={setMessage}
                onFocus={() => setFocused(true)}
                onBlur={() => setFocused(false)}
                maxLength={MAX_LENGTH}
                editable={!loading}
                multiline
              />

              <Text
                style={[
                  styles.counter,
                  message.length >= MAX_LENGTH * 0.9 && {
                    color: colors.warning,
                  },
                ]}
              >
                {message.length}/{MAX_LENGTH}
              </Text>

              {QUICK_PROMPTS.length > 0 && (
                <ScrollView
                  horizontal
                  showsHorizontalScrollIndicator={false}
                  keyboardShouldPersistTaps="handled"
                  contentContainerStyle={styles.chipsRow}
                >
                  {QUICK_PROMPTS.map((prompt) => (
                    <Pressable
                      key={prompt}
                      disabled={loading}
                      onPress={() => setMessage(prompt)}
                      style={({ pressed }) => [
                        styles.chip,
                        pressed && styles.chipPressed,
                      ]}
                      accessibilityRole="button"
                      accessibilityLabel={`Use prompt: ${prompt}`}
                    >
                      <Text style={styles.chipText}>{prompt}</Text>
                    </Pressable>
                  ))}
                </ScrollView>
              )}

              <PrimaryButton
                label="Send message"
                loadingLabel="Sending..."
                loading={loading}
                disabled={!canSend}
                onPress={sendMessage}
              />
            </View>

            {/* Waiting state */}
            {loading && (
              <View style={styles.waitingBox}>
                <TypingDots />
                <Text style={styles.waitingText}>
                  {useCloud
                    ? "Waiting for the cloud server. The first request can take a while."
                    : "Waiting for your local server..."}
                </Text>
              </View>
            )}

            {/* Result */}
            {result && !loading && <ResultCard result={result} />}
          </Animated.View>
        </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

/* -------------------------------------------------------------------------- */
/*  Styles                                                                    */
/* -------------------------------------------------------------------------- */

const cardShadow = Platform.select({
  ios: {
    shadowColor: "#000",
    shadowOffset: { width: 0, height: 8 },
    shadowOpacity: 0.25,
    shadowRadius: 16,
  },
  android: { elevation: 6 },
  default: {},
});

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
    paddingBottom: 40,
    width: "100%",
    maxWidth: 560,
    alignSelf: "center",
  },

  /* Header */
  header: {
    alignItems: "center",
    marginBottom: 28,
    marginTop: 8,
  },
  logo: {
    width: 56,
    height: 56,
    borderRadius: 18,
    backgroundColor: colors.accent,
    alignItems: "center",
    justifyContent: "center",
    marginBottom: 16,
    ...cardShadow,
  },
  logoText: {
    fontSize: 26,
    fontWeight: "800",
    color: colors.accentText,
  },
  title: {
    fontSize: 26,
    fontWeight: "800",
    color: colors.text,
    textAlign: "center",
    letterSpacing: 0.2,
  },
  subtitle: {
    marginTop: 6,
    fontSize: 13,
    color: colors.textMuted,
    textAlign: "center",
  },

  /* Cards */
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
    marginBottom: 12,
  },
  label: {
    fontSize: 15,
    fontWeight: "700",
    color: colors.text,
  },

  /* Status pill */
  pill: {
    flexDirection: "row",
    alignItems: "center",
    backgroundColor: colors.surfaceAlt,
    paddingHorizontal: 10,
    paddingVertical: 4,
    borderRadius: 999,
  },
  pillDot: {
    width: 8,
    height: 8,
    borderRadius: 4,
    marginRight: 6,
  },
  pillText: {
    fontSize: 12,
    fontWeight: "600",
  },

  /* Backend switch */
  switchTrack: {
    flexDirection: "row",
    backgroundColor: colors.bg,
    borderRadius: 12,
    padding: 4,
  },
  switchIndicator: {
    position: "absolute",
    top: 4,
    bottom: 4,
    left: 4,
    borderRadius: 9,
    backgroundColor: colors.accent,
  },
  switchOption: {
    flex: 1,
    paddingVertical: 12,
    alignItems: "center",
  },
  switchText: {
    fontSize: 15,
    fontWeight: "700",
    color: colors.textMuted,
  },
  switchTextActive: {
    color: colors.accentText,
  },
  backendUrl: {
    marginTop: 12,
    fontSize: 12,
    color: colors.textMuted,
  },

  /* Input */
  input: {
    backgroundColor: colors.bg,
    borderWidth: 1.5,
    borderColor: colors.border,
    borderRadius: 12,
    padding: 14,
    minHeight: 110,
    maxHeight: 220,
    fontSize: 16,
    color: colors.text,
    textAlignVertical: "top",
  },
  inputFocused: {
    borderColor: colors.accent,
  },
  counter: {
    alignSelf: "flex-end",
    marginTop: 6,
    fontSize: 12,
    color: colors.textMuted,
  },
  clearText: {
    fontSize: 13,
    fontWeight: "600",
    color: colors.accent,
  },
  chipsRow: {
    paddingVertical: 12,
  },
  chip: {
    backgroundColor: colors.surfaceAlt,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 999,
    paddingHorizontal: 14,
    paddingVertical: 8,
    marginRight: 8,
  },
  chipPressed: {
    backgroundColor: colors.border,
  },
  chipText: {
    fontSize: 13,
    color: colors.text,
  },

  /* Button */
  button: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: colors.accent,
    paddingVertical: 15,
    borderRadius: 12,
  },
  buttonDisabled: {
    opacity: 0.45,
  },
  buttonText: {
    color: colors.accentText,
    fontWeight: "800",
    fontSize: 16,
  },

  /* Waiting */
  waitingBox: {
    alignItems: "center",
    paddingVertical: 24,
  },
  dotsRow: {
    flexDirection: "row",
    height: 20,
    alignItems: "flex-end",
  },
  dot: {
    width: 10,
    height: 10,
    borderRadius: 5,
    backgroundColor: colors.accent,
    marginHorizontal: 4,
  },
  waitingText: {
    marginTop: 12,
    fontSize: 13,
    color: colors.textMuted,
    textAlign: "center",
  },

  /* Result */
  resultCard: {
    backgroundColor: colors.surface,
    borderRadius: 18,
    borderWidth: 1,
    borderColor: colors.accentDark,
    borderLeftWidth: 5,
    borderLeftColor: colors.accent,
    padding: 18,
    ...cardShadow,
  },
  resultCardError: {
    backgroundColor: colors.dangerBg,
    borderColor: colors.danger,
    borderLeftColor: colors.danger,
  },
  resultHeader: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    marginBottom: 10,
  },
  resultTitle: {
    fontSize: 15,
    fontWeight: "700",
    color: colors.accent,
  },
  resultMeta: {
    fontSize: 12,
    color: colors.textMuted,
  },
  resultText: {
    fontSize: 15,
    lineHeight: 23,
    color: colors.text,
  },
});