import React, { useEffect, useRef, useState } from "react";
import {
  ActivityIndicator,
  Animated,
  Easing,
  LayoutChangeEvent,
  Pressable,
  StyleSheet,
  Text,
  View,
} from "react-native";
import { Backend, Status, colors } from "../theme";

export function BackendSwitch({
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

  const onLayout = (e: LayoutChangeEvent) => setTrackWidth(e.nativeEvent.layout.width);
  const translateX = slide.interpolate({
    inputRange: [0, 1],
    outputRange: [0, segmentWidth],
  });

  return (
    <View style={[styles.switchTrack, disabled && { opacity: 0.6 }]} onLayout={onLayout}>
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

export function SegmentedTabs<T extends string>({
  options,
  value,
  onChange,
}: {
  options: { key: T; label: string; badge?: number }[];
  value: T;
  onChange: (next: T) => void;
}) {
  return (
    <View style={styles.tabsWrap}>
      {options.map((opt) => {
        const active = opt.key === value;
        return (
          <Pressable
            key={opt.key}
            onPress={() => onChange(opt.key)}
            style={[styles.tabBtn, active && styles.tabBtnActive]}
            accessibilityRole="button"
          >
            <Text style={[styles.tabText, active && styles.tabTextActive]}>
              {opt.label}
              {opt.badge !== undefined && opt.badge > 0 ? ` (${opt.badge})` : ""}
            </Text>
          </Pressable>
        );
      })}
    </View>
  );
}

export function StatusPill({ status }: { status: Status }) {
  const config = {
    idle: { color: colors.textMuted, label: "Not tested" },
    online: { color: colors.success, label: "Connected" },
    offline: { color: colors.danger, label: "Unreachable" },
  }[status];

  return (
    <View style={styles.pill}>
      <View style={[styles.pillDot, { backgroundColor: config.color }]} />
      <Text style={[styles.pillText, { color: config.color }]}>{config.label}</Text>
    </View>
  );
}

export function TypingDots() {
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
              opacity: dot.interpolate({ inputRange: [0, 1], outputRange: [0.35, 1] }),
              transform: [
                {
                  translateY: dot.interpolate({ inputRange: [0, 1], outputRange: [0, -6] }),
                },
              ],
            },
          ]}
        />
      ))}
    </View>
  );
}

export function PrimaryButton({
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
      >
        {loading && (
          <ActivityIndicator size="small" color={colors.accentText} style={{ marginRight: 10 }} />
        )}
        <Text style={styles.buttonText}>{loading ? loadingLabel : label}</Text>
      </Pressable>
    </Animated.View>
  );
}

const styles = StyleSheet.create({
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
    paddingVertical: 10,
    alignItems: "center",
  },
  switchText: {
    fontSize: 14,
    fontWeight: "700",
    color: colors.textMuted,
  },
  switchTextActive: {
    color: colors.accentText,
  },
  tabsWrap: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 6,
    backgroundColor: colors.bg,
    borderRadius: 12,
    padding: 4,
  },
  tabBtn: {
    flexGrow: 1,
    paddingVertical: 9,
    paddingHorizontal: 10,
    borderRadius: 9,
    alignItems: "center",
  },
  tabBtnActive: {
    backgroundColor: colors.accent,
  },
  tabText: {
    fontSize: 13,
    fontWeight: "700",
    color: colors.textMuted,
  },
  tabTextActive: {
    color: colors.accentText,
  },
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
  button: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: colors.accent,
    paddingVertical: 14,
    borderRadius: 12,
  },
  buttonDisabled: {
    opacity: 0.45,
  },
  buttonText: {
    color: colors.accentText,
    fontWeight: "800",
    fontSize: 15,
  },
});
