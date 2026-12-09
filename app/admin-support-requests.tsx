import React, { useEffect, useState } from 'react';
import {
  View, Text, StyleSheet, FlatList, TouchableOpacity, ActivityIndicator,
  Modal, TextInput, ScrollView, Linking, Platform, Switch,
} from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { Stack, router } from 'expo-router';
import { api } from '../utils/api';
import { showAlert } from '../utils/alert';
import { registerWebPush } from '../utils/webPush';

const STATUSES = [
  { id: '',            label: 'All',        color: '#6b7280' },
  { id: 'new',         label: 'New',        color: '#2563eb' },
  { id: 'in_progress', label: 'In progress', color: '#d97706' },
  { id: 'resolved',    label: 'Resolved',   color: '#16a34a' },
  { id: 'closed',      label: 'Closed',     color: '#6b7280' },
];

const CATEGORY_LABEL: Record<string, string> = {
  bug: 'Bug', billing: 'Billing', feature: 'Idea', other: 'Other',
};

function fmt(ts: string) {
  try { return new Date(ts).toLocaleString('uk-UA', { dateStyle: 'short', timeStyle: 'short' }); }
  catch { return ''; }
}

export default function AdminSupportRequests() {
  const [items, setItems] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [filter, setFilter] = useState('');
  const [selected, setSelected] = useState<any>(null);
  const [notes, setNotes] = useState('');
  const [saving, setSaving] = useState(false);

  // ── Notification settings (email / push / telegram) ──
  const [showNotify, setShowNotify] = useState(false);
  const [notify, setNotify] = useState<any>({ email: true, push: true, telegram: true, email_address: '' });
  const [notifyStatus, setNotifyStatus] = useState<any>({});
  const [notifyLoading, setNotifyLoading] = useState(false);
  const [notifySaving, setNotifySaving] = useState<string | null>(null);
  const [notifyTesting, setNotifyTesting] = useState(false);
  const [notifyResult, setNotifyResult] = useState<any>(null);

  const load = async () => {
    setLoading(true);
    try {
      const r = await api.listSupportRequests({ status: filter || undefined, limit: 100 });
      setItems(r?.items || []);
    } catch (e: any) {
      showAlert('Error', e?.response?.data?.detail || 'Could not load');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { load(); }, [filter]);

  const loadNotify = async () => {
    setNotifyLoading(true);
    try {
      const r = await api.getSupportNotify();
      setNotify({ ...(r?.settings || {}) });
      setNotifyStatus({ ...(r?.status || {}) });
    } catch (e: any) {
      showAlert('Error', e?.response?.data?.detail || 'Could not load notification settings');
    } finally {
      setNotifyLoading(false);
    }
  };

  const openNotify = () => {
    setShowNotify(true);
    setNotifyResult(null);
    loadNotify();
  };

  const saveNotify = async (patch: { email?: boolean; push?: boolean; telegram?: boolean; email_address?: string }) => {
    const key = Object.keys(patch)[0];
    setNotify((prev: any) => ({ ...prev, ...patch }));
    setNotifySaving(key);
    try {
      const r = await api.updateSupportNotify(patch);
      if (r?.settings) setNotify({ ...r.settings });
      if (r?.status) setNotifyStatus({ ...r.status });
    } catch (e: any) {
      showAlert('Error', e?.response?.data?.detail || 'Could not save');
      loadNotify();
    } finally {
      setNotifySaving(null);
    }
  };

  const enablePushHere = async () => {
    setNotifySaving('push-device');
    try {
      const r = await registerWebPush();
      if (!r.ok) {
        if (r.reason === 'permission-denied') {
          showAlert('Push blocked', 'Allow notifications for this site in the browser settings, then try again.');
        } else if (r.reason?.startsWith('fetch-key-failed')) {
          showAlert('Push is not set up', 'Add the VAPID keys in Integrations → Web Push (VAPID).');
        } else {
          showAlert('Push is not available', `This device cannot subscribe (${r.reason}).`);
        }
        return;
      }
      showAlert('Push is on', 'This browser will now get support alerts.');
      await loadNotify();
    } finally {
      setNotifySaving(null);
    }
  };

  const sendNotifyTest = async () => {
    setNotifyTesting(true);
    setNotifyResult(null);
    try {
      const r = await api.testSupportNotify();
      setNotifyResult(r?.result || {});
    } catch (e: any) {
      showAlert('Error', e?.response?.data?.detail || 'Could not send the test');
    } finally {
      setNotifyTesting(false);
    }
  };

  const updateStatus = async (status: string) => {
    if (!selected) return;
    setSaving(true);
    try {
      await api.updateSupportRequest(selected.request_id, { status, notes });
      showAlert('Done', 'Status updated');
      setSelected(null);
      load();
    } catch (e: any) {
      showAlert('Error', e?.response?.data?.detail || 'Failed');
    } finally {
      setSaving(false);
    }
  };

  return (
    <View style={styles.container}>
      <Stack.Screen options={{ title: 'Support requests' }} />

      {/* Notification settings for new support requests */}
      <View style={styles.notifyBar}>
        <TouchableOpacity style={styles.notifyBtn} onPress={openNotify} data-testid="support-notify-open">
          <Ionicons name="notifications-outline" size={16} color="#2563eb" />
          <Text style={styles.notifyBtnText}>Notification settings</Text>
        </TouchableOpacity>
      </View>

      {/* Filter chips */}
      <ScrollView horizontal showsHorizontalScrollIndicator={false} style={styles.filterBar} contentContainerStyle={{ gap: 6, paddingHorizontal: 12 }}>
        {STATUSES.map((s) => (
          <TouchableOpacity
            key={s.id || 'all'}
            style={[styles.chip, filter === s.id && { backgroundColor: s.color, borderColor: s.color }]}
            onPress={() => setFilter(s.id)}
            data-testid={`filter-${s.id || 'all'}`}
          >
            <Text style={[styles.chipText, filter === s.id && { color: '#fff' }]}>{s.label}</Text>
          </TouchableOpacity>
        ))}
      </ScrollView>

      {loading ? (
        <ActivityIndicator style={{ marginTop: 40 }} color="#2563eb" />
      ) : (
        <FlatList
          data={items}
          keyExtractor={(it) => it.request_id}
          contentContainerStyle={items.length === 0 ? styles.emptyWrap : { paddingHorizontal: 12, paddingVertical: 8 }}
          ListEmptyComponent={
            <View style={styles.empty}>
              <Ionicons name="mail-open-outline" size={48} color="#9ca3af" />
              <Text style={styles.emptyText}>No requests yet</Text>
            </View>
          }
          renderItem={({ item }) => {
            const st = STATUSES.find((s) => s.id === item.status) || STATUSES[0];
            return (
              <TouchableOpacity
                style={styles.card}
                onPress={() => { setSelected(item); setNotes(item.admin_notes || ''); }}
                data-testid={`req-${item.request_id}`}
              >
                <View style={styles.cardHead}>
                  <View style={[styles.statusBadge, { backgroundColor: st.color + '20' }]}>
                    <Text style={[styles.statusBadgeText, { color: st.color }]}>{st.label}</Text>
                  </View>
                  <Text style={styles.catLabel}>{CATEGORY_LABEL[item.category] || item.category}</Text>
                  <Text style={styles.time}>{fmt(item.created_at)}</Text>
                </View>
                <Text style={styles.subject}>{item.subject || '(no subject)'}</Text>
                <Text style={styles.from}>{item.name} · {item.email}</Text>
                <Text style={styles.preview} numberOfLines={2}>{item.message}</Text>
              </TouchableOpacity>
            );
          }}
        />
      )}

      {/* Detail modal */}
      <Modal visible={!!selected} animationType="slide" transparent onRequestClose={() => setSelected(null)}>
        <View style={styles.modalBg}>
          <View style={styles.modal}>
            <View style={styles.modalHeader}>
              <Text style={styles.modalTitle}>{selected?.subject || 'Request'}</Text>
              <TouchableOpacity onPress={() => setSelected(null)} data-testid="close-detail-btn">
                <Ionicons name="close" size={24} color="#6b7280" />
              </TouchableOpacity>
            </View>
            {selected && (
              <ScrollView style={{ maxHeight: 500 }}>
                <Text style={styles.label}>From</Text>
                <Text style={styles.value}>{selected.name}</Text>
                <TouchableOpacity onPress={() => Linking.openURL(`mailto:${selected.email}`)} data-testid="reply-email-btn">
                  <Text style={[styles.value, { color: '#2563eb', textDecorationLine: 'underline' }]}>{selected.email}</Text>
                </TouchableOpacity>

                <Text style={styles.label}>Category</Text>
                <Text style={styles.value}>{CATEGORY_LABEL[selected.category] || selected.category}</Text>

                <Text style={styles.label}>Message</Text>
                <Text style={styles.msgFull}>{selected.message}</Text>

                <Text style={styles.label}>Internal notes</Text>
                <TextInput
                  value={notes}
                  onChangeText={setNotes}
                  placeholder="What you did, what you decided, who you're forwarding to..."
                  multiline
                  numberOfLines={4}
                  style={styles.notes}
                  data-testid="notes-input"
                />

                {selected.user_id && (
                  <Text style={styles.meta}>👤 User ID: {selected.user_id}</Text>
                )}
                {selected.ip && <Text style={styles.meta}>🌐 IP: {selected.ip}</Text>}
                <Text style={styles.meta}>🆔 {selected.request_id}</Text>
              </ScrollView>
            )}

            <View style={styles.actionRow}>
              <TouchableOpacity style={[styles.actBtn, { backgroundColor: '#2563eb' }]} onPress={() => updateStatus('in_progress')} disabled={saving} data-testid="mark-progress-btn">
                <Text style={styles.actBtnText}>Start</Text>
              </TouchableOpacity>
              <TouchableOpacity style={[styles.actBtn, { backgroundColor: '#16a34a' }]} onPress={() => updateStatus('resolved')} disabled={saving} data-testid="mark-resolved-btn">
                <Text style={styles.actBtnText}>Resolved</Text>
              </TouchableOpacity>
              <TouchableOpacity style={[styles.actBtn, { backgroundColor: '#6b7280' }]} onPress={() => updateStatus('closed')} disabled={saving} data-testid="mark-closed-btn">
                <Text style={styles.actBtnText}>Close</Text>
              </TouchableOpacity>
            </View>
          </View>
        </View>
      </Modal>

      {/* Notifications modal: email / push / telegram */}
      <Modal visible={showNotify} animationType="slide" transparent onRequestClose={() => setShowNotify(false)}>
        <View style={styles.modalBg}>
          <View style={styles.modal}>
            <View style={styles.modalHeader}>
              <Text style={styles.modalTitle}>Alert me about new requests</Text>
              <TouchableOpacity onPress={() => setShowNotify(false)} data-testid="close-notify-btn">
                <Ionicons name="close" size={24} color="#6b7280" />
              </TouchableOpacity>
            </View>

            {notifyLoading ? (
              <ActivityIndicator style={{ marginVertical: 30 }} color="#2563eb" />
            ) : (
              <ScrollView style={{ maxHeight: 520 }}>
                <Text style={styles.notifyHint}>
                  Pick the channels that alert you when a new message arrives in the support inbox.
                </Text>

                {/* 1. Email */}
                <View style={styles.chanCard} data-testid="notify-email-card">
                  <View style={styles.chanHead}>
                    <Ionicons name="mail-outline" size={20} color="#2563eb" />
                    <Text style={styles.chanTitle}>Email</Text>
                    <Switch
                      value={!!notify.email}
                      onValueChange={(v) => saveNotify({ email: v })}
                      trackColor={{ true: '#2563eb' }}
                      disabled={notifySaving === 'email'}
                      data-testid="notify-email-switch"
                    />
                  </View>
                  <View style={{ flexDirection: 'row', gap: 8, alignItems: 'center' }}>
                    <TextInput
                      value={notify.email_address || ''}
                      onChangeText={(t) => setNotify((prev: any) => ({ ...prev, email_address: t }))}
                      onEndEditing={() => { if ((notify.email_address || '').trim()) saveNotify({ email_address: (notify.email_address || '').trim() }); }}
                      placeholder="support@ono-fix.com"
                      autoCapitalize="none"
                      keyboardType="email-address"
                      style={[styles.chanInput, { flex: 1 }]}
                      data-testid="notify-email-address"
                    />
                    <TouchableOpacity
                      style={[styles.smallBtn, notifySaving === 'email_address' && { opacity: 0.5 }]}
                      onPress={() => { if ((notify.email_address || '').trim()) saveNotify({ email_address: (notify.email_address || '').trim() }); }}
                      disabled={notifySaving === 'email_address'}
                      data-testid="notify-email-save"
                    >
                      <Text style={styles.smallBtnText}>Save</Text>
                    </TouchableOpacity>
                  </View>
                  <Text style={[styles.chanState, { color: notifyStatus.email_ready ? '#16a34a' : '#dc2626' }]}>
                    {notifyStatus.email_ready
                      ? 'A sender is configured. Press Save to keep a new address.'
                      : 'No email sender yet. Add a Resend or SendGrid key in Integrations.'}
                  </Text>
                  {!notifyStatus.email_ready && (
                    <TouchableOpacity onPress={() => router.push('/admin-integrations')} data-testid="notify-email-setup">
                      <Text style={styles.chanLink}>Open Integrations →</Text>
                    </TouchableOpacity>
                  )}
                </View>

                {/* 2. Push */}
                <View style={styles.chanCard} data-testid="notify-push-card">
                  <View style={styles.chanHead}>
                    <Ionicons name="phone-portrait-outline" size={20} color="#7c3aed" />
                    <Text style={styles.chanTitle}>Push (this browser)</Text>
                    <Switch
                      value={!!notify.push}
                      onValueChange={(v) => saveNotify({ push: v })}
                      trackColor={{ true: '#7c3aed' }}
                      disabled={notifySaving === 'push'}
                      data-testid="notify-push-switch"
                    />
                  </View>
                  <Text style={[styles.chanState, { color: notifyStatus.push_ready ? '#16a34a' : '#dc2626' }]}>
                    {notifyStatus.push_ready
                      ? `${notifyStatus.push_devices || 0} browser(s) subscribed for admin and support accounts.`
                      : 'VAPID keys are missing. Add them in Integrations → Web Push (VAPID).'}
                  </Text>
                  <View style={{ flexDirection: 'row', gap: 8, marginTop: 8, flexWrap: 'wrap' }}>
                    <TouchableOpacity
                      style={[styles.smallBtn, notifySaving === 'push-device' && { opacity: 0.5 }]}
                      onPress={enablePushHere}
                      disabled={notifySaving === 'push-device'}
                      data-testid="notify-push-enable"
                    >
                      <Text style={styles.smallBtnText}>Enable push on this browser</Text>
                    </TouchableOpacity>
                    {!notifyStatus.push_ready && (
                      <TouchableOpacity style={styles.smallBtnGhost} onPress={() => router.push('/admin-integrations')}>
                        <Text style={styles.smallBtnGhostText}>Open Integrations</Text>
                      </TouchableOpacity>
                    )}
                  </View>
                </View>

                {/* 3. Telegram */}
                <View style={styles.chanCard} data-testid="notify-telegram-card">
                  <View style={styles.chanHead}>
                    <Ionicons name="paper-plane-outline" size={20} color="#0ea5e9" />
                    <Text style={styles.chanTitle}>Telegram</Text>
                    <Switch
                      value={!!notify.telegram}
                      onValueChange={(v) => saveNotify({ telegram: v })}
                      trackColor={{ true: '#0ea5e9' }}
                      disabled={notifySaving === 'telegram'}
                      data-testid="notify-telegram-switch"
                    />
                  </View>
                  <Text style={[styles.chanState, { color: notifyStatus.telegram_token_ready ? '#16a34a' : '#dc2626' }]}>
                    {!notifyStatus.telegram_token_ready
                      ? 'Telegram is not set up for the admin yet. Add a bot token, then link your chat.'
                      : notifyStatus.telegram_admin_chats
                        ? `${notifyStatus.telegram_admin_chats} admin chat(s) linked${notifyStatus.telegram_bot_username ? ` to @${notifyStatus.telegram_bot_username}` : ''}.`
                        : 'Bot token is set, but no admin chat is linked yet.'}
                  </Text>
                  <View style={{ flexDirection: 'row', gap: 8, marginTop: 8, flexWrap: 'wrap' }}>
                    {!notifyStatus.telegram_token_ready ? (
                      <TouchableOpacity style={styles.smallBtn} onPress={() => { setShowNotify(false); router.push('/admin-integrations'); }} data-testid="notify-telegram-setup">
                        <Text style={styles.smallBtnText}>Set up Telegram</Text>
                      </TouchableOpacity>
                    ) : (
                      <TouchableOpacity style={styles.smallBtn} onPress={() => { setShowNotify(false); router.push('/notification-settings'); }} data-testid="notify-telegram-link">
                        <Text style={styles.smallBtnText}>Connect my Telegram</Text>
                      </TouchableOpacity>
                    )}
                    <TouchableOpacity style={styles.smallBtnGhost} onPress={loadNotify}>
                      <Text style={styles.smallBtnGhostText}>Refresh status</Text>
                    </TouchableOpacity>
                  </View>
                </View>

                <TouchableOpacity
                  style={[styles.testBtn, notifyTesting && { opacity: 0.5 }]}
                  onPress={sendNotifyTest}
                  disabled={notifyTesting}
                  data-testid="notify-test-btn"
                >
                  {notifyTesting
                    ? <ActivityIndicator color="#fff" />
                    : <Text style={styles.testBtnText}>Send a test alert</Text>}
                </TouchableOpacity>

                {notifyResult && (
                  <View style={{ marginTop: 12 }} data-testid="notify-test-result">
                    {Object.keys(notifyResult).map((ch) => {
                      const r = notifyResult[ch] || {};
                      return (
                        <Text key={ch} style={[styles.chanState, { color: r.sent ? '#16a34a' : '#dc2626' }]}>
                          {ch === 'email' ? 'Email' : ch === 'push' ? 'Push' : 'Telegram'}: {r.sent ? 'sent ✅' : (r.error || 'not sent')}
                        </Text>
                      );
                    })}
                  </View>
                )}
              </ScrollView>
            )}
          </View>
        </View>
      </Modal>
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#f9fafb' },
  filterBar: { backgroundColor: '#fff', paddingVertical: 10, borderBottomWidth: 1, borderBottomColor: '#e5e7eb', maxHeight: 50 },
  chip: { paddingHorizontal: 12, paddingVertical: 6, borderRadius: 14, backgroundColor: '#f3f4f6', borderWidth: 1, borderColor: '#e5e7eb' },
  chipText: { fontSize: 12, color: '#374151', fontWeight: '600' },

  card: { backgroundColor: '#fff', padding: 14, borderRadius: 10, marginBottom: 8, borderWidth: 1, borderColor: '#e5e7eb' },
  cardHead: { flexDirection: 'row', alignItems: 'center', gap: 8, marginBottom: 8 },
  statusBadge: { paddingHorizontal: 8, paddingVertical: 3, borderRadius: 8 },
  statusBadgeText: { fontSize: 10, fontWeight: '800', textTransform: 'uppercase' },
  catLabel: { fontSize: 11, color: '#6b7280', fontWeight: '600' },
  time: { fontSize: 10, color: '#9ca3af', marginLeft: 'auto' },
  subject: { fontSize: 14, fontWeight: '700', color: '#111827' },
  from: { fontSize: 11, color: '#6b7280', marginTop: 2 },
  preview: { fontSize: 12, color: '#374151', marginTop: 6, lineHeight: 17 },

  emptyWrap: { flexGrow: 1, justifyContent: 'center' },
  empty: { alignItems: 'center', padding: 32 },
  emptyText: { fontSize: 14, color: '#6b7280', marginTop: 12 },

  modalBg: { flex: 1, backgroundColor: 'rgba(0,0,0,0.5)', justifyContent: 'flex-end' },
  modal: { backgroundColor: '#fff', borderTopLeftRadius: 20, borderTopRightRadius: 20, padding: 16, maxHeight: '90%' },
  modalHeader: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', marginBottom: 12 },
  modalTitle: { fontSize: 16, fontWeight: '800', color: '#111827', flex: 1, marginRight: 12 },

  label: { fontSize: 11, fontWeight: '700', color: '#6b7280', textTransform: 'uppercase', marginTop: 12 },
  value: { fontSize: 14, color: '#111827', marginTop: 4 },
  msgFull: { fontSize: 13, color: '#374151', marginTop: 4, lineHeight: 19, backgroundColor: '#f9fafb', padding: 12, borderRadius: 8 },
  notes: { borderWidth: 1, borderColor: '#d1d5db', borderRadius: 10, padding: 10, marginTop: 4, fontSize: 13, minHeight: 80, textAlignVertical: 'top' },
  meta: { fontSize: 10, color: '#9ca3af', marginTop: 4 },

  actionRow: { flexDirection: 'row', gap: 8, marginTop: 16 },
  actBtn: { flex: 1, paddingVertical: 12, borderRadius: 10, alignItems: 'center' },
  actBtnText: { color: '#fff', fontSize: 13, fontWeight: '700' },

  notifyBar: { backgroundColor: '#fff', paddingHorizontal: 12, paddingTop: 10 },
  notifyBtn: {
    flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 6,
    borderWidth: 1, borderColor: '#bfdbfe', backgroundColor: '#eff6ff',
    borderRadius: 10, paddingVertical: 8,
  },
  notifyBtnText: { fontSize: 12, fontWeight: '700', color: '#2563eb' },

  notifyHint: { fontSize: 12, color: '#6b7280', lineHeight: 17, marginBottom: 10 },
  chanCard: { borderWidth: 1, borderColor: '#e5e7eb', borderRadius: 12, padding: 12, marginBottom: 10 },
  chanHead: { flexDirection: 'row', alignItems: 'center', gap: 8, marginBottom: 6 },
  chanTitle: { fontSize: 14, fontWeight: '700', color: '#111827', flex: 1 },
  chanInput: {
    borderWidth: 1, borderColor: '#d1d5db', borderRadius: 8, paddingHorizontal: 10, paddingVertical: 8,
    fontSize: 13, color: '#111827', marginTop: 4,
  },
  chanState: { fontSize: 11, marginTop: 6, lineHeight: 16 },
  chanLink: { fontSize: 12, color: '#2563eb', fontWeight: '700', marginTop: 6 },
  smallBtn: { backgroundColor: '#2563eb', borderRadius: 8, paddingHorizontal: 12, paddingVertical: 8 },
  smallBtnText: { color: '#fff', fontSize: 12, fontWeight: '700' },
  smallBtnGhost: { borderWidth: 1, borderColor: '#d1d5db', borderRadius: 8, paddingHorizontal: 12, paddingVertical: 8 },
  smallBtnGhostText: { color: '#374151', fontSize: 12, fontWeight: '700' },
  testBtn: { backgroundColor: '#111827', borderRadius: 10, paddingVertical: 12, alignItems: 'center', marginTop: 4, marginBottom: 16 },
  testBtnText: { color: '#fff', fontSize: 13, fontWeight: '700' },
});
