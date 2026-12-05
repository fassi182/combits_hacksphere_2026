import React, { useState } from "react";
import { Platform, Pressable, ScrollView, StyleSheet, Text, View } from "react-native";
import { ProcessingLog, TraceSummary, cardShadow, colors } from "../theme";

function StepBadge({ stepName }: { stepName: string }) {
  const labels: Record<string, string> = {
    gemini_extraction: "1. Gemini Extraction (STT / OCR / NLU)",
    customer_memory_lookup: "2. Customer Memory & History",
    unit_normalization_and_matching: "3. Unit Normalization & Smart Matching",
    stock_and_pricing_engine: "4. Live Stock, Substitutes & Bulk Pricing",
    risk_guardrails: "5. Risk & Anomaly Guardrails",
    awaiting_customer_confirmation: "6. Sent Confirmation Request",
    order_confirmed: "6. Order Confirmed & Stock Deducted",
    post_confirm_edit_applied: "6. Post-Confirm v2 Diff Applied",
    credit_fraud_gate: "6. Credit / Fraud Owner Gate",
    packed_order_guard: "6. Packed Order Edit Blocked",
    out_of_scope_router: "6. Complaint / Out-of-Scope Routed",
    order_only_filter: "2. Order-Only Filter (Non-Order Ignored)",
  };
  return <Text style={styles.stepTitle}>{labels[stepName] || stepName}</Text>;
}

export function TraceDetailPanel({ log }: { log: ProcessingLog }) {
  const [showRawJson, setShowRawJson] = useState(false);
  const extracted = log.extracted_data || {};
  const steps: Record<string, any>[] = Array.isArray(extracted.pipeline_steps)
    ? extracted.pipeline_steps
    : [];
  const items: Record<string, any>[] = Array.isArray(extracted.items) ? extracted.items : [];

  return (
    <View style={styles.detailWrap}>
      {/* Token & Metadata Strip */}
      <View style={styles.tokenStrip}>
        <View style={styles.tokenCell}>
          <Text style={styles.tokenVal}>{log.token_usage?.prompt_tokens ?? 0}</Text>
          <Text style={styles.tokenLbl}>Prompt Tok</Text>
        </View>
        <View style={styles.tokenCell}>
          <Text style={styles.tokenVal}>{log.token_usage?.completion_tokens ?? 0}</Text>
          <Text style={styles.tokenLbl}>Output Tok</Text>
        </View>
        <View style={styles.tokenCell}>
          <Text style={[styles.tokenVal, { color: colors.success }]}>
            {log.token_usage?.total_tokens ?? 0}
          </Text>
          <Text style={styles.tokenLbl}>Total Tok</Text>
        </View>
        <View style={styles.tokenCell}>
          <Text style={styles.tokenVal}>{Math.round(log.processing_time || 0)} ms</Text>
          <Text style={styles.tokenLbl}>Latency</Text>
        </View>
      </View>

      {extracted.transcript && (
        <View style={styles.transcriptBox}>
          <Text style={styles.sectionMiniTitle}>
            Transcript / OCR ({extracted.detected_language || "unknown"} · Intent:{" "}
            {extracted.intent || "n/a"}):
          </Text>
          <Text style={styles.transcriptText} selectable>
            "{extracted.transcript}"
          </Text>
        </View>
      )}

      {/* Pipeline Steps Timeline */}
      {steps.length > 0 && (
        <View style={{ marginTop: 8 }}>
          <Text style={styles.sectionMiniTitle}>Pipeline Execution Steps:</Text>
          {steps.map((st, idx) => (
            <View key={idx} style={styles.stepCard}>
              <StepBadge stepName={st.step || `step_${idx + 1}`} />
              <Text style={styles.stepBody} selectable>
                {JSON.stringify(
                  Object.fromEntries(Object.entries(st).filter(([k]) => k !== "step")),
                  null,
                  2
                )}
              </Text>
            </View>
          ))}
        </View>
      )}

      {/* Extracted Items JSON Summary */}
      {items.length > 0 && (
        <View style={{ marginTop: 8 }}>
          <Text style={styles.sectionMiniTitle}>Extracted Items ({items.length}):</Text>
          {items.map((it, idx) => (
            <View key={idx} style={styles.itemPill}>
              <Text style={styles.itemPillText}>
                {it.item || "?"} · qty={it.quantity ?? "?"} {it.unit || ""}
                {it.brand ? ` · brand=${it.brand}` : ""} · conf=
                {Math.round(Number(it.confidence || 0) * 100)}%
              </Text>
            </View>
          ))}
        </View>
      )}

      <Pressable onPress={() => setShowRawJson((v) => !v)} style={styles.rawToggleBtn}>
        <Text style={styles.rawToggleText}>
          {showRawJson ? "Hide Raw Trace JSON" : "Show Raw Trace JSON"}
        </Text>
      </Pressable>

      {showRawJson && (
        <View style={styles.jsonBox}>
          <Text style={styles.jsonText} selectable>
            {JSON.stringify(log, null, 2)}
          </Text>
        </View>
      )}
    </View>
  );
}

export function TraceInspectorView({
  logs,
  traceSummary,
  onExportJson,
}: {
  logs: ProcessingLog[];
  traceSummary: TraceSummary | null;
  onExportJson: () => void;
}) {
  const [filter, setFilter] = useState<"all" | "text" | "voice" | "image" | "flagged">("all");
  const [expandedId, setExpandedId] = useState<string | null>(
    logs.length > 0 ? logs[0].log_id : null
  );

  const filteredLogs = logs.filter((lg) => {
    if (filter === "all") return true;
    if (filter === "flagged") return (lg.risk_flags || []).length > 0;
    return lg.input_type === filter;
  });

  return (
    <View>
      {/* Aggregate Token & Latency Metrics */}
      <View style={styles.card}>
        <View style={styles.cardHeader}>
          <Text style={styles.label}>AI Traceability & Token Telemetry</Text>
          <Pressable onPress={onExportJson} style={styles.exportBtn}>
            <Text style={styles.exportBtnText}>Export Traces (JSON)</Text>
          </Pressable>
        </View>

        <View style={styles.kpiGrid}>
          <View style={styles.kpiBox}>
            <Text style={styles.kpiVal}>{traceSummary?.total_runs ?? logs.length}</Text>
            <Text style={styles.kpiLbl}>Pipeline Runs</Text>
          </View>
          <View style={styles.kpiBox}>
            <Text style={styles.kpiVal}>{traceSummary?.total_tokens ?? 0}</Text>
            <Text style={styles.kpiLbl}>
              Total Tokens ({traceSummary?.prompt_tokens ?? 0} in /{" "}
              {traceSummary?.completion_tokens ?? 0} out)
            </Text>
          </View>
          <View style={styles.kpiBox}>
            <Text style={styles.kpiVal}>{Math.round(traceSummary?.avg_processing_ms ?? 0)} ms</Text>
            <Text style={styles.kpiLbl}>Avg Latency</Text>
          </View>
          <View style={styles.kpiBox}>
            <Text style={styles.kpiVal}>
              T:{traceSummary?.by_input_type?.text ?? 0} · V:
              {traceSummary?.by_input_type?.voice ?? 0} · I:
              {traceSummary?.by_input_type?.image ?? 0}
            </Text>
            <Text style={styles.kpiLbl}>Text / Voice / Image</Text>
          </View>
        </View>

        {traceSummary && Object.keys(traceSummary.risk_flag_counts || {}).length > 0 && (
          <View style={styles.flagWrap}>
            {Object.entries(traceSummary.risk_flag_counts).map(([flag, count]) => (
              <View key={flag} style={styles.flagBadge}>
                <Text style={styles.flagBadgeText}>
                  {flag}: {count}
                </Text>
              </View>
            ))}
          </View>
        )}
      </View>

      {/* Trace List */}
      <View style={styles.card}>
        <Text style={[styles.label, { marginBottom: 8 }]}>
          Inspectable Pipeline Traces ({filteredLogs.length})
        </Text>

        <ScrollView
          horizontal
          showsHorizontalScrollIndicator={false}
          contentContainerStyle={styles.filterRow}
        >
          {(
            [
              { key: "all", label: "All Runs" },
              { key: "text", label: "Text" },
              { key: "voice", label: "Voice" },
              { key: "image", label: "Image OCR" },
              { key: "flagged", label: "With Risk Flags" },
            ] as const
          ).map((f) => (
            <Pressable
              key={f.key}
              onPress={() => setFilter(f.key)}
              style={[styles.filterChip, filter === f.key && styles.filterChipActive]}
            >
              <Text
                style={[styles.filterChipText, filter === f.key && styles.filterChipTextActive]}
              >
                {f.label}
              </Text>
            </Pressable>
          ))}
        </ScrollView>

        {filteredLogs.length === 0 ? (
          <Text style={styles.emptyText}>No trace logs recorded for this filter yet.</Text>
        ) : (
          filteredLogs.map((lg) => {
            const expanded = expandedId === lg.log_id;
            return (
              <View key={lg.log_id} style={styles.logCard}>
                <Pressable
                  onPress={() => setExpandedId(expanded ? null : lg.log_id)}
                  style={styles.logHeader}
                >
                  <View style={{ flex: 1 }}>
                    <Text style={styles.logTitle}>
                      {lg.input_type.toUpperCase()} · {lg.extracted_data?.intent || lg.processing_stage}
                      {lg.order_id ? ` · ${lg.order_id}` : ""}
                    </Text>
                    <Text style={styles.logMeta}>
                      {lg.log_id} · Conf: {Math.round((lg.confidence || 0) * 100)}% ·{" "}
                      {lg.token_usage?.total_tokens ?? 0} tok · {Math.round(lg.processing_time)} ms
                    </Text>
                  </View>
                  <Text style={styles.expandHint}>{expanded ? "▲ Hide" : "▼ Inspect"}</Text>
                </Pressable>

                {lg.risk_flags?.length > 0 && (
                  <View style={styles.flagWrap}>
                    {lg.risk_flags.map((fl) => (
                      <View key={fl} style={styles.flagBadge}>
                        <Text style={styles.flagBadgeText}>{fl}</Text>
                      </View>
                    ))}
                  </View>
                )}

                {expanded && <TraceDetailPanel log={lg} />}
              </View>
            );
          })
        )}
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
    padding: 16,
    marginBottom: 16,
    ...cardShadow,
  },
  cardHeader: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    marginBottom: 10,
  },
  label: {
    fontSize: 15,
    fontWeight: "700",
    color: colors.text,
  },
  exportBtn: {
    backgroundColor: colors.accent,
    borderRadius: 8,
    paddingHorizontal: 10,
    paddingVertical: 6,
  },
  exportBtnText: {
    fontSize: 11,
    fontWeight: "800",
    color: colors.accentText,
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
  kpiVal: {
    fontSize: 16,
    fontWeight: "800",
    color: colors.accent,
  },
  kpiLbl: {
    fontSize: 11,
    color: colors.textMuted,
    marginTop: 2,
  },
  flagWrap: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 6,
    marginTop: 8,
  },
  flagBadge: {
    backgroundColor: colors.warningBg,
    borderWidth: 1,
    borderColor: colors.warning,
    borderRadius: 6,
    paddingHorizontal: 8,
    paddingVertical: 3,
  },
  flagBadgeText: {
    fontSize: 11,
    fontWeight: "700",
    color: colors.warning,
  },
  filterRow: {
    gap: 8,
    paddingBottom: 10,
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
    paddingVertical: 10,
  },
  logCard: {
    backgroundColor: colors.bg,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 12,
    padding: 12,
    marginBottom: 10,
  },
  logHeader: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
  },
  logTitle: {
    fontSize: 13,
    fontWeight: "700",
    color: colors.text,
  },
  logMeta: {
    fontSize: 11,
    color: colors.textMuted,
    marginTop: 2,
  },
  expandHint: {
    fontSize: 11,
    fontWeight: "700",
    color: colors.accent,
    marginLeft: 8,
  },
  detailWrap: {
    marginTop: 10,
    paddingTop: 10,
    borderTopWidth: 1,
    borderTopColor: colors.border,
  },
  tokenStrip: {
    flexDirection: "row",
    gap: 6,
  },
  tokenCell: {
    flex: 1,
    backgroundColor: colors.surface,
    borderRadius: 8,
    padding: 8,
    alignItems: "center",
  },
  tokenVal: {
    fontSize: 13,
    fontWeight: "800",
    color: colors.accent,
  },
  tokenLbl: {
    fontSize: 10,
    color: colors.textMuted,
    marginTop: 2,
  },
  transcriptBox: {
    marginTop: 8,
    backgroundColor: colors.surface,
    borderRadius: 8,
    padding: 8,
  },
  sectionMiniTitle: {
    fontSize: 11,
    fontWeight: "700",
    color: colors.accent,
    marginBottom: 4,
  },
  transcriptText: {
    fontSize: 12,
    color: colors.text,
  },
  stepCard: {
    backgroundColor: colors.surface,
    borderLeftWidth: 3,
    borderLeftColor: colors.accent,
    borderRadius: 8,
    padding: 8,
    marginBottom: 6,
  },
  stepTitle: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.text,
    marginBottom: 3,
  },
  stepBody: {
    fontSize: 11,
    color: colors.textMuted,
    fontFamily: Platform.OS === "web" ? "monospace" : undefined,
  },
  itemPill: {
    backgroundColor: colors.surfaceAlt,
    borderRadius: 8,
    paddingHorizontal: 10,
    paddingVertical: 5,
    marginBottom: 4,
  },
  itemPillText: {
    fontSize: 11,
    color: colors.text,
  },
  rawToggleBtn: {
    marginTop: 8,
    backgroundColor: colors.surfaceAlt,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 8,
    paddingVertical: 6,
    alignItems: "center",
  },
  rawToggleText: {
    fontSize: 11,
    fontWeight: "700",
    color: colors.accent,
  },
  jsonBox: {
    marginTop: 8,
    backgroundColor: colors.surface,
    borderRadius: 8,
    padding: 8,
  },
  jsonText: {
    fontSize: 11,
    color: colors.text,
    fontFamily: Platform.OS === "web" ? "monospace" : undefined,
  },
});
