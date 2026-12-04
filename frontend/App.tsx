
import React, { useState } from "react";
import {
  View,
  Text,
  TextInput,
  Pressable,
  StyleSheet,
  ActivityIndicator,
  ScrollView,
} from "react-native";

const LOCAL_API_URL = "http://127.0.0.1:8000";
const CLOUD_API_URL = "https://combits-hacksphere-2026.onrender.com";

export default function App() {
  const [message, setMessage] = useState("");
  const [response, setResponse] = useState("");
  const [loading, setLoading] = useState(false);

  // Default backend: Local
  const [useCloud, setUseCloud] = useState(false);

  const API_URL = useCloud ? CLOUD_API_URL : LOCAL_API_URL;

  const sendMessage = async () => {
    if (!message.trim()) return;

    setLoading(true);
    setResponse("");

    try {
      const result = await fetch(`${API_URL}/api/v1/message`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ message }),
      });

      const data = await result.json();

      if (!result.ok) {
        throw new Error(data.detail || "Request failed");
      }

      setResponse(data.reply);
    } catch (error) {
      setResponse(
        error instanceof Error
          ? error.message
          : "Could not connect to backend"
      );
    } finally {
      setLoading(false);
    }
  };

  return (
    <ScrollView contentContainerStyle={styles.container}>
      <Text style={styles.title}>Hackathon Integration Demo</Text>

      <Text style={styles.subtitle}>
        React Native + FastAPI + MongoDB + Gemini
      </Text>

      {/* Backend Selection */}
      <View style={styles.backendBox}>
        <Text style={styles.label}>Select Backend</Text>

        <View style={styles.switchContainer}>
          <Pressable
            style={[
              styles.switchButton,
              !useCloud && styles.activeButton,
            ]}
            onPress={() => {
              setUseCloud(false);
              setResponse("");
            }}
          >
            <Text
              style={[
                styles.switchText,
                !useCloud && styles.activeText,
              ]}
            >
              Local
            </Text>
          </Pressable>

          <Pressable
            style={[
              styles.switchButton,
              useCloud && styles.activeButton,
            ]}
            onPress={() => {
              setUseCloud(true);
              setResponse("");
            }}
          >
            <Text
              style={[
                styles.switchText,
                useCloud && styles.activeText,
              ]}
            >
              Cloud
            </Text>
          </Pressable>
        </View>

        <Text style={styles.backendUrl}>
          {API_URL}
        </Text>
      </View>

      {/* Message Input */}
      <Text style={styles.label}>Enter your message</Text>

      <TextInput
        style={styles.input}
        placeholder="Type something..."
        value={message}
        onChangeText={setMessage}
        multiline
      />

      {/* Send Button */}
      <Pressable
        style={[
          styles.button,
          loading && styles.disabledButton,
        ]}
        onPress={sendMessage}
        disabled={loading}
      >
        <Text style={styles.buttonText}>
          {loading ? "Sending..." : "Send Message"}
        </Text>
      </Pressable>

      {loading && <ActivityIndicator style={styles.loader} />}

      {/* Response */}
      {response ? (
        <View style={styles.responseBox}>
          <Text style={styles.label}>
            {useCloud ? "Cloud Backend Response" : "Local Backend Response"}
          </Text>

          <Text style={styles.response}>{response}</Text>
        </View>
      ) : null}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: {
    flexGrow: 1,
    justifyContent: "center",
    padding: 24,
    backgroundColor: "#f4f6f9",
  },
  title: {
    fontSize: 26,
    fontWeight: "bold",
    textAlign: "center",
    marginBottom: 8,
  },
  subtitle: {
    textAlign: "center",
    color: "#64748b",
    marginBottom: 30,
  },
  backendBox: {
    backgroundColor: "white",
    padding: 16,
    borderRadius: 10,
    marginBottom: 25,
    borderWidth: 1,
    borderColor: "#cbd5e1",
  },
  label: {
    fontSize: 16,
    fontWeight: "600",
    marginBottom: 10,
    color: "#1e293b",
  },
  switchContainer: {
    flexDirection: "row",
    backgroundColor: "#e2e8f0",
    borderRadius: 8,
    padding: 4,
  },
  switchButton: {
    flex: 1,
    padding: 12,
    alignItems: "center",
    borderRadius: 6,
  },
  activeButton: {
    backgroundColor: "#2563eb",
  },
  switchText: {
    color: "#334155",
    fontWeight: "600",
  },
  activeText: {
    color: "white",
  },
  backendUrl: {
    fontSize: 11,
    color: "#64748b",
    marginTop: 12,
  },
  input: {
    backgroundColor: "white",
    borderWidth: 1,
    borderColor: "#cbd5e1",
    borderRadius: 10,
    padding: 14,
    minHeight: 100,
    textAlignVertical: "top",
  },
  button: {
    backgroundColor: "#2563eb",
    padding: 15,
    borderRadius: 10,
    alignItems: "center",
    marginTop: 16,
  },
  disabledButton: {
    opacity: 0.6,
  },
  buttonText: {
    color: "white",
    fontWeight: "bold",
    fontSize: 16,
  },
  loader: {
    marginTop: 20,
  },
  responseBox: {
    marginTop: 25,
    padding: 18,
    backgroundColor: "white",
    borderRadius: 10,
  },
  response: {
    fontSize: 15,
    color: "#334155",
    lineHeight: 23,
  },
});
