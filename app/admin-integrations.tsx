/**
 * Admin: Integration Keys & Feature Toggles
 *
 * Lets the admin paste in SendGrid / Stripe / Plivo / VAPID / Telegram
 * credentials and toggle each notification channel on/off. Stored on the
 * backend in db.integration_keys; secrets are returned masked.
 */
import React, { useEffect, useState } from 'react';
import {
  View, Text, TextInput, ScrollView, TouchableOpacity,
  StyleSheet, ActivityIndicator, Switch, Platform, Linking,
} from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { router } from 'expo-router';
import { api, BACKEND_BASE_URL } from '../utils/api';
import { showAlert } from '../utils/alert';

type KeyDef = { id: string; label: string; placeholder: string; secret?: boolean };

const SECTIONS: { title: string; toggle?: string; toggleLabel?: string; keys: KeyDef[]; testSms?: boolean; telegramSetup?: boolean }[] = [
  {
    title: 'Resend (Email — default)',
    toggle: 'enable_email_notifications',
    toggleLabel: 'Enable email notifications',
    keys: [
      { id: 'email_provider', label: 'Email provider (resend / sendgrid)', placeholder: 'resend — default; sendgrid — fallback' },
      { id: 'resend_api_key', label: 'Resend API Key', placeholder: 're_xxxxxxxxxxxxxxxxxxxx', secret: true },
      { id: 'resend_from_email', label: 'From email (verified domain)', placeholder: 'onboarding@resend.dev or noreply@your-domain.com' },
    ],
  },
  {
    title: 'SendGrid (Email — fallback)',
    keys: [
      { id: 'sendgrid_api_key', label: 'API Key', placeholder: 'SG.xxxxxxxxxxxxxxxxxxxx', secret: true },
      { id: 'sendgrid_from_email', label: 'From email', placeholder: 'noreply@your-domain.com' },
    ],
  },
  {
    title: 'Stripe (Payments & Identity)',
    note: 'The same Secret Key powers both card payments and Stripe Identity (provider ID verification). There is no separate Identity key — just paste your real Stripe Secret Key here. In your Stripe Dashboard, enable Identity and add the events identity.verification_session.verified / processing / requires_input to the same webhook endpoint.',
    toggle: 'enable_stripe_payments',
    toggleLabel: 'Accept payments via Stripe',
    keys: [
      { id: 'stripe_secret_key', label: 'Secret Key', placeholder: 'sk_test_xxx or sk_live_xxx', secret: true },
      { id: 'stripe_publishable_key', label: 'Publishable Key', placeholder: 'pk_test_xxx or pk_live_xxx' },
      { id: 'stripe_webhook_secret', label: 'Webhook Signing Secret', placeholder: 'whsec_xxxxxxxxxxxx', secret: true },
      { id: 'stripe_currency', label: 'Currency (3-letter ISO)', placeholder: 'usd, eur — default usd' },
    ],
  },
  {
    title: 'Platform commission',
    keys: [
      { id: 'commission_paid_by', label: 'Who pays the commission (client / executor)', placeholder: 'client — added on top for the client; executor — deducted from the pro' },
    ],
  },
  {
    title: 'PayPal (manual split)',
    toggle: 'enable_paypal',
    toggleLabel: 'Accept payments via PayPal',
    keys: [
      { id: 'paypal_platform_email', label: 'Platform PayPal email', placeholder: 'admin@yourbrand.com' },
    ],
  },
  {
    title: 'Zelle',
    toggle: 'enable_zelle',
    toggleLabel: 'Accept payments via Zelle',
    keys: [
      { id: 'zelle_platform_handle', label: 'Platform Zelle email or phone', placeholder: 'admin@yourbrand.com or +1234567890' },
    ],
  },
  {
    title: 'Venmo',
    toggle: 'enable_venmo',
    toggleLabel: 'Accept payments via Venmo',
    keys: [
      { id: 'venmo_platform_handle', label: 'Platform Venmo username (without @)', placeholder: 'onofix-platform' },
    ],
  },
  {
    title: 'Card / bank transfer (manual)',
    toggle: 'enable_bank_transfer',
    toggleLabel: 'Accept direct transfers to a card/account',
    keys: [
      { id: 'bank_platform_details', label: 'Platform details (card/bank/routing)', placeholder: 'Bank of America 1234 5678 9012 (John Doe)' },
    ],
  },
  {
    title: 'Finix (USA — auto-split + Apple/Google Pay)',
    toggle: 'enable_finix',
    toggleLabel: 'Accept payments via Finix',
    keys: [
      { id: 'finix_environment', label: 'Environment (sandbox / live)', placeholder: 'sandbox — default' },
      { id: 'finix_api_username', label: 'API Username', placeholder: 'USxxxxxxxxxxxxxxxxx' },
      { id: 'finix_api_password', label: 'API Password', placeholder: 'secret API key password', secret: true },
      { id: 'finix_application_id', label: 'Application ID', placeholder: 'APxxxxxxxxxxxxxxxxx' },
      { id: 'finix_platform_merchant_id', label: 'Platform Merchant ID', placeholder: 'MUxxxxxxxxxxxxxxxxx' },
      { id: 'finix_platform_identity_id', label: 'Platform Identity ID', placeholder: 'IDxxxxxxxxxxxxxxxxx' },
    ],
  },
  {
    title: 'Giftbit (loyalty rewards — gift cards)',
    toggle: 'enable_giftbit',
    toggleLabel: 'Auto-issue via Giftbit (OFF = manual: admin enters code in Rewards requests)',
    keys: [
      { id: 'giftbit_environment', label: 'Environment (testbed / production)', placeholder: 'testbed — default' },
      { id: 'giftbit_api_key', label: 'API Key (Bearer token)', placeholder: 'paste your Giftbit API key', secret: true },
      { id: 'giftbit_default_brand', label: 'Default brand code (optional)', placeholder: 'e.g. amazonus' },
    ],
  },
  {
    title: 'Help Center / Support',
    keys: [
      { id: 'support_email', label: 'Contact email', placeholder: 'support@yourbrand.com' },
      { id: 'support_phone', label: 'Support phone (optional)', placeholder: '+1 555 000 0000' },
    ],
  },
  {
    title: 'Infobip (SMS — default)',
    toggle: 'enable_sms_notifications',
    toggleLabel: 'Enable SMS notifications',
    testSms: true,
    keys: [
      { id: 'sms_provider', label: 'SMS provider (infobip / plivo)', placeholder: 'infobip — default; plivo — fallback' },
      { id: 'infobip_base_url', label: 'Base URL (account-specific)', placeholder: 'https://xxxxx.api.infobip.com' },
      { id: 'infobip_api_key', label: 'API Key', placeholder: 'xxxxxxxx-xxxx-...', secret: true },
      { id: 'infobip_sender', label: 'Sender (number or name)', placeholder: '18335925136' },
    ],
  },
  {
    title: 'Plivo (SMS — fallback)',
    keys: [
      { id: 'plivo_auth_id', label: 'Auth ID', placeholder: 'MAXXXXXXXXXXXXXXXXXX' },
      { id: 'plivo_auth_token', label: 'Auth Token', placeholder: 'xxxxxxxxxxxxxxxxxxxxxxxxxxxxxx', secret: true },
      { id: 'plivo_src', label: 'Sender number (10DLC / Toll-Free)', placeholder: '+12025551234' },
    ],
  },
  {
    title: 'Web Push (VAPID)',
    toggle: 'enable_push_notifications',
    toggleLabel: 'Enable browser push notifications',
    keys: [
      { id: 'vapid_public_key', label: 'Public Key', placeholder: 'BLxxxxxxxxxxxxxxxxxxxxxx' },
      { id: 'vapid_private_key', label: 'Private Key', placeholder: 'xxxxxxxxxxxxxxxxxxxxxx', secret: true },
      { id: 'vapid_subject_email', label: 'Subject email', placeholder: 'mailto:admin@your-domain.com' },
    ],
  },
  {
    title: 'Telegram (Bot)',
    toggle: 'enable_telegram_notifications',
    toggleLabel: 'Enable Telegram notifications',
    telegramSetup: true,
    keys: [
      { id: 'telegram_bot_token', label: 'Bot Token (from @BotFather)', placeholder: '7234567890:AAxxxxxxxxxxxxx', secret: true },
      { id: 'telegram_admin_chat_id', label: 'Admin chat ID (optional — for a group/channel)', placeholder: '-1001234567890 or leave empty' },
    ],
  },
];

export default function AdminIntegrations() {
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [values, setValues] = useState<Record<string, any>>({});
  const [testPhone, setTestPhone] = useState('');
  const [testingSms, setTestingSms] = useState(false);
  const [smsResult, setSmsResult] = useState<any>(null);
  const [tgBusy, setTgBusy] = useState(false);
  const [tgStatus, setTgStatus] = useState<any>(null);
  const [tgConnected, setTgConnected] = useState(false);
  const [soro, setSoro] = useState<any>(null);
  const [soroBusy, setSoroBusy] = useState(false);
  const [soroEmbed, setSoroEmbed] = useState('');
  const [soroRss, setSoroRss] = useState('');
  const [emailReplies, setEmailReplies] = useState<any>(null);
  const [repliesBusy, setRepliesBusy] = useState(false);

  useEffect(() => { load(); loadSoro(); loadEmailReplies(); }, []);

  const loadEmailReplies = async () => {
    try { setEmailReplies(await api.adminGetEmailRepliesStatus()); } catch { /* ignore */ }
  };

  const setupEmailReplies = async () => {
    setRepliesBusy(true);
    try {
      const res = await api.adminSetupEmailReplies();
      await loadEmailReplies();
      if (res?.webhook_registered) {
        showAlert('Email replies connected', `Client email replies will now appear in the chat. Reply address: ${res.reply_address}`);
      } else {
        showAlert('Partly connected', `Reply address: ${res.reply_address}. The webhook was not registered — ${(res?.warnings || []).join('; ') || 'check Resend'}`);
      }
    } catch (e: any) {
      showAlert('Error', e?.response?.data?.detail || 'Could not connect email replies');
    } finally { setRepliesBusy(false); }
  };

  const loadSoro = async () => {
    try { const d = await api.adminGetSoro(); setSoro(d); setSoroEmbed(d?.embed_url || ''); setSoroRss(d?.rss_url || ''); } catch { /* ignore */ }
  };

  const saveSoroRss = async () => {
    setSoroBusy(true);
    try {
      const res = await api.adminSetSoroRss(soroRss.trim());
      setSoro((prev: any) => ({ ...(prev || {}), rss_url: res.rss_url }));
      setSoroRss(res.rss_url || '');
      showAlert('Saved', res.rss_url ? 'RSS feed saved. Google-friendly pages will appear at /blog.' : 'RSS cleared.');
    } catch (e: any) {
      showAlert('Error', e?.response?.data?.detail || 'Could not save RSS URL');
    } finally { setSoroBusy(false); }
  };

  const syncSoroRss = async () => {
    setSoroBusy(true);
    try {
      const res = await api.adminSyncSoroRss(soroRss.trim() || undefined);
      await loadSoro();
      if (res?.ok) {
        showAlert('Sync complete', `Imported ${res.imported}, updated ${res.updated} (feed items: ${res.total_items}).`);
      } else {
        showAlert('Sync issue', res?.error || 'Could not sync feed.');
      }
    } catch (e: any) {
      showAlert('Error', e?.response?.data?.detail || 'Could not sync RSS feed');
    } finally { setSoroBusy(false); }
  };

  const saveSoroEmbed = async () => {
    setSoroBusy(true);
    try {
      const res = await api.adminSetSoroEmbed(soroEmbed.trim());
      setSoro((prev: any) => ({ ...(prev || {}), embed_url: res.embed_url }));
      setSoroEmbed(res.embed_url || '');
      showAlert('Saved', res.embed_url ? 'Blog embed saved. View it at /soro-blog.' : 'Embed cleared.');
    } catch (e: any) {
      showAlert('Error', e?.response?.data?.detail || 'Could not save embed');
    } finally { setSoroBusy(false); }
  };

  const generateSoroToken = async () => {
    setSoroBusy(true);
    try {
      const res = await api.adminRotateSoroToken();
      setSoro((prev: any) => ({ ...(prev || {}), ...res, configured: true }));
      showAlert('Token generated', 'Copy the Webhook URL and Token into your Soro dashboard (custom webhook integration).');
    } catch (e: any) {
      showAlert('Error', e?.response?.data?.detail || 'Could not generate token');
    } finally { setSoroBusy(false); }
  };

  const copyText = async (label: string, text: string) => {
    try {
      if (Platform.OS === 'web' && (navigator as any)?.clipboard) {
        await (navigator as any).clipboard.writeText(text);
        showAlert('Copied', `${label} copied to clipboard`);
      } else {
        showAlert(label, text);
      }
    } catch { showAlert(label, text); }
  };

  const load = async () => {
    try {
      const data = await api.adminGetIntegrationKeys();
      setValues(data || {});
    } catch (e: any) {
      showAlert('Error', e?.response?.data?.detail || 'Could not load settings');
    } finally { setLoading(false); }
  };

  const setVal = (k: string, v: any) => setValues((s) => ({ ...s, [k]: v }));

  const save = async () => {
    setSaving(true);
    try {
      // Don't re-send masked values (containing bullet •) — only fields the admin actually changed
      const patch: any = {};
      for (const [k, v] of Object.entries(values)) {
        if (typeof v === 'string' && v.includes('•')) continue;
        if (k.endsWith('_set')) continue;
        patch[k] = v;
      }
      await api.adminUpdateIntegrationKeys(patch);
      showAlert('Saved', 'Integration keys updated');
      load();
    } catch (e: any) {
      showAlert('Error', e?.response?.data?.detail || 'Could not save');
    } finally { setSaving(false); }
  };

  const sendTestSms = async () => {
    if (!testPhone.trim()) { showAlert('Error', 'Enter a phone number in E.164 format, e.g. +14155551234'); return; }
    setTestingSms(true); setSmsResult(null);
    try {
      const res = await api.adminTestSms(testPhone.trim());
      setSmsResult(res);
    } catch (e: any) {
      setSmsResult({ ok: false, error: e?.response?.data?.detail || 'Request failed' });
    } finally { setTestingSms(false); }
  };

  const refreshTgStatus = async () => {
    try {
      const st = await api.adminTelegramStatus();
      setTgStatus(st);
      const link = await api.telegramLinkStatus();
      setTgConnected(!!link?.connected);
    } catch {}
  };

  const registerWebhook = async () => {
    setTgBusy(true);
    try {
      const res = await api.adminTelegramSetup(BACKEND_BASE_URL);
      showAlert(res?.ok ? 'Webhook registered' : 'Setup finished',
        res?.ok ? `Bot @${res.bot_username} is ready. Webhook set.` : `Bot @${res.bot_username || '?'} — webhook may not be set. Check the URL.`);
      await refreshTgStatus();
    } catch (e: any) {
      showAlert('Error', e?.response?.data?.detail || 'Setup failed. Save the bot token first.');
    } finally { setTgBusy(false); }
  };

  const connectTelegram = async () => {
    setTgBusy(true);
    try {
      const res = await api.telegramLinkStart();
      if (res?.deep_link) {
        Linking.openURL(res.deep_link);
        showAlert('Connect Telegram', 'Telegram will open — press START. Then tap "Refresh status" here.');
      }
    } catch (e: any) {
      showAlert('Error', e?.response?.data?.detail || 'Could not start linking. Register the webhook first.');
    } finally { setTgBusy(false); }
  };

  if (loading) return <View style={s.center}><ActivityIndicator size="large" /></View>;

  return (
    <View style={s.root}>
      <View style={s.header}>
        <TouchableOpacity onPress={() => router.back()}><Ionicons name="chevron-back" size={26} color="#111827" /></TouchableOpacity>
        <Text style={s.title}>Integrations & keys</Text>
        <View style={{ width: 26 }} />
      </View>
      <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 16, paddingBottom: 100 }}>
        {SECTIONS.map((sec) => (
          <View key={sec.title} style={s.card}>
            <Text style={s.sectionTitle}>{sec.title}</Text>
            {(sec as any).note ? <Text style={s.sectionNote}>{(sec as any).note}</Text> : null}
            {sec.toggle ? (
              <View style={s.toggleRow}>
                <Text style={s.toggleLabel}>{sec.toggleLabel}</Text>
                <Switch
                  value={!!values[sec.toggle]}
                  onValueChange={(v) => setVal(sec.toggle!, v)}
                  data-testid={`toggle-${sec.toggle}`}
                />
              </View>
            ) : null}
            {sec.keys.map((k) => {
              const isSetField = `${k.id}_set` in values;
              const isSet = !!values[`${k.id}_set`];
              const currentVal = values[k.id];
              const masked = typeof currentVal === 'string' && currentVal.includes('•');
              return (
                <View key={k.id} style={{ marginBottom: 12 }}>
                  <Text style={s.label}>
                    {k.label}
                    {isSetField && isSet ? <Text style={{ color: '#16a34a', fontSize: 12 }}>  ✓ saved</Text> : null}
                  </Text>
                  <TextInput
                    style={[s.input, masked && { color: '#9ca3af' }]}
                    placeholder={k.placeholder}
                    value={typeof currentVal === 'string' ? currentVal : ''}
                    onChangeText={(v) => setVal(k.id, v)}
                    secureTextEntry={!!k.secret && Platform.OS !== 'web' && !masked}
                    autoCapitalize="none"
                    autoCorrect={false}
                    data-testid={`input-${k.id}`}
                  />
                  {masked ? (
                    <TouchableOpacity onPress={() => setVal(k.id, '')} style={s.clearBtn}>
                      <Text style={s.clearBtnText}>Clear field and enter a new key</Text>
                    </TouchableOpacity>
                  ) : null}
                </View>
              );
            })}
            {sec.testSms ? (
              <View style={s.testBox} data-testid="twilio-test-box">
                <Text style={s.label}>Send a test SMS</Text>
                <TextInput
                  style={s.input}
                  placeholder="+14155551234"
                  value={testPhone}
                  onChangeText={setTestPhone}
                  autoCapitalize="none"
                  autoCorrect={false}
                  data-testid="input-test-sms-phone"
                />
                <TouchableOpacity
                  style={[s.testBtn, testingSms && { opacity: 0.5 }]}
                  onPress={sendTestSms}
                  disabled={testingSms}
                  data-testid="send-test-sms-btn"
                >
                  {testingSms ? <ActivityIndicator color="#fff" /> : <Text style={s.testBtnText}>Send test SMS</Text>}
                </TouchableOpacity>
                {smsResult ? (
                  <View style={[s.resultBox, { backgroundColor: smsResult.ok ? '#ecfdf5' : '#fef2f2', borderColor: smsResult.ok ? '#a7f3d0' : '#fecaca' }]} data-testid="test-sms-result">
                    <Text style={{ fontSize: 13, fontWeight: '700', color: smsResult.ok ? '#047857' : '#b91c1c' }}>
                      {smsResult.ok ? '✓ Plivo accepted the message' : '✗ SMS failed'}
                    </Text>
                    {smsResult.api_id ? <Text style={s.resultLine}>API ID: {smsResult.api_id}</Text> : null}
                    {smsResult.message_uuid ? <Text style={s.resultLine}>Message UUID: {smsResult.message_uuid}</Text> : null}
                    {smsResult.plivo_error_message ? <Text style={s.resultLine}>{smsResult.plivo_error_message}</Text> : null}
                    {smsResult.error ? <Text style={s.resultLine}>{smsResult.error}</Text> : null}
                    {smsResult.ok ? <Text style={[s.resultLine, { marginTop: 6, fontStyle: 'italic' }]}>Note: "accepted" means Plivo queued it — final delivery still depends on 10DLC / Toll-Free registration.</Text> : null}
                  </View>
                ) : null}
              </View>
            ) : null}
            {sec.telegramSetup ? (
              <View style={s.testBox} data-testid="telegram-setup-box">
                <Text style={s.tgHint}>
                  Steps: 1) paste the bot token above and tap "Save all changes". 2) tap "Register webhook". 3) tap "Connect my Telegram" and press START in the bot.
                </Text>
                <TouchableOpacity
                  style={[s.testBtn, tgBusy && { opacity: 0.5 }]}
                  onPress={registerWebhook}
                  disabled={tgBusy}
                  data-testid="tg-register-webhook-btn"
                >
                  {tgBusy ? <ActivityIndicator color="#fff" /> : <Text style={s.testBtnText}>Register webhook</Text>}
                </TouchableOpacity>
                <TouchableOpacity
                  style={[s.testBtn, { backgroundColor: '#0088cc', marginTop: 8 }, tgBusy && { opacity: 0.5 }]}
                  onPress={connectTelegram}
                  disabled={tgBusy}
                  data-testid="tg-connect-btn"
                >
                  <Text style={s.testBtnText}>{tgConnected ? '✓ Connected — reconnect' : 'Connect my Telegram'}</Text>
                </TouchableOpacity>
                <TouchableOpacity onPress={refreshTgStatus} style={{ marginTop: 10 }} data-testid="tg-refresh-btn">
                  <Text style={{ color: '#2563eb', fontWeight: '600', fontSize: 13 }}>Refresh status</Text>
                </TouchableOpacity>
                {tgStatus ? (
                  <View style={[s.resultBox, { backgroundColor: '#f9fafb', borderColor: '#e5e7eb' }]} data-testid="tg-status">
                    <Text style={s.resultLine}>Bot: {tgStatus.bot_username ? '@' + tgStatus.bot_username : '—'}</Text>
                    <Text style={s.resultLine}>Token configured: {tgStatus.token_configured ? 'yes' : 'no'}</Text>
                    <Text style={s.resultLine}>Admin chats receiving alerts: {(tgStatus.admin_chat_ids || []).length}</Text>
                    <Text style={s.resultLine}>My Telegram: {tgConnected ? 'connected ✓' : 'not connected'}</Text>
                    {tgStatus.webhook?.url ? <Text style={s.resultLine}>Webhook: set ✓</Text> : <Text style={s.resultLine}>Webhook: not set</Text>}
                  </View>
                ) : null}
              </View>
            ) : null}
          </View>
        ))}

        {/* ── Soro — Blog auto-publish (trysoro.com) ── */}
        <View style={s.card} data-testid="soro-integration-card">
          <Text style={s.sectionTitle}>Soro — Blog auto-publish</Text>
          <Text style={s.sectionNote}>
            Soro (trysoro.com) writes SEO articles. The RSS method below is recommended — the backend
            fetches your feed and serves Google-friendly pages at ono-fix.com/blog and /blog/&lt;article&gt;.
          </Text>

          <Text style={[s.label, { color: '#111827', fontWeight: '700' }]}>Recommended: RSS feed → SEO blog</Text>
          <Text style={s.label}>Soro RSS feed URL</Text>
          <TextInput
            style={s.input}
            value={soroRss}
            onChangeText={setSoroRss}
            placeholder="https://app.trysoro.com/api/rss/xxxxxxxx"
            autoCapitalize="none"
            data-testid="soro-rss-input"
          />
          <View style={{ flexDirection: 'row', gap: 10 }}>
            <TouchableOpacity
              style={[s.testBtn, { backgroundColor: '#7c3aed', flex: 1 }, soroBusy && { opacity: 0.5 }]}
              onPress={saveSoroRss}
              disabled={soroBusy}
              data-testid="soro-save-rss-btn"
            >
              {soroBusy ? <ActivityIndicator color="#fff" /> : <Text style={s.testBtnText}>Save RSS</Text>}
            </TouchableOpacity>
            <TouchableOpacity
              style={[s.testBtn, { backgroundColor: '#2563eb', flex: 1 }, soroBusy && { opacity: 0.5 }]}
              onPress={syncSoroRss}
              disabled={soroBusy}
              data-testid="soro-sync-rss-btn"
            >
              {soroBusy ? <ActivityIndicator color="#fff" /> : <Text style={s.testBtnText}>Sync now</Text>}
            </TouchableOpacity>
          </View>
          {soro?.rss_url ? (
            <Text style={[s.resultLine, { marginTop: 8, color: '#16a34a' }]}>
              ✓ RSS connected · {soro?.soro_posts_count ?? 0} articles imported{soro?.rss_last_sync ? ` · last sync ${new Date(soro.rss_last_sync).toLocaleString('en-US')}` : ''}
            </Text>
          ) : null}
          <Text style={[s.resultLine, { marginTop: 6, color: '#6b7280' }]}>Auto-syncs every 3 hours. View live blog at /blog.</Text>

          <View style={{ height: 16 }} />
          <Text style={[s.label, { color: '#6b7280' }]}>Alternative: embed widget (client-side, not indexed by Google)</Text>

          <Text style={s.label}>Soro embed URL or {'<script>'} snippet</Text>
          <TextInput
            style={s.input}
            value={soroEmbed}
            onChangeText={setSoroEmbed}
            placeholder="https://app.trysoro.com/api/embed/xxxxxxxx"
            autoCapitalize="none"
            data-testid="soro-embed-input"
          />
          <TouchableOpacity
            style={[s.testBtn, { backgroundColor: '#7c3aed' }, soroBusy && { opacity: 0.5 }]}
            onPress={saveSoroEmbed}
            disabled={soroBusy}
            data-testid="soro-save-embed-btn"
          >
            {soroBusy ? <ActivityIndicator color="#fff" /> : <Text style={s.testBtnText}>Save blog embed</Text>}
          </TouchableOpacity>
          {soro?.embed_url ? <Text style={[s.resultLine, { marginTop: 8, color: '#16a34a' }]}>✓ Blog connected — view at /soro-blog</Text> : null}

          <View style={{ height: 14 }} />
          <Text style={[s.label, { color: '#6b7280' }]}>Advanced: webhook auto-publish (only if your Soro plan supports custom webhooks)</Text>

          <Text style={s.label}>Webhook URL</Text>
          <TouchableOpacity onPress={() => soro?.webhook_url && copyText('Webhook URL', soro.webhook_url)} activeOpacity={0.7}>
            <Text style={[s.input, { color: '#374151' }]} selectable data-testid="soro-webhook-url">{soro?.webhook_url || '—'}</Text>
          </TouchableOpacity>

          <Text style={[s.label, { marginTop: 12 }]}>
            Secret token {soro?.configured ? <Text style={{ color: '#16a34a', fontSize: 12 }}>  ✓ set</Text> : <Text style={{ color: '#b45309', fontSize: 12 }}>  not set</Text>}
          </Text>
          <TouchableOpacity onPress={() => soro?.token && copyText('Token', soro.token)} activeOpacity={0.7}>
            <Text style={[s.input, { color: soro?.token ? '#374151' : '#9ca3af' }]} selectable data-testid="soro-token">
              {soro?.token || 'Generate a token to enable Soro'}
            </Text>
          </TouchableOpacity>

          <TouchableOpacity
            style={[s.testBtn, { backgroundColor: '#7c3aed' }, soroBusy && { opacity: 0.5 }]}
            onPress={generateSoroToken}
            disabled={soroBusy}
            data-testid="soro-generate-token-btn"
          >
            {soroBusy ? <ActivityIndicator color="#fff" /> : <Text style={s.testBtnText}>{soro?.configured ? 'Regenerate token' : 'Generate token'}</Text>}
          </TouchableOpacity>
          {soro?.configured ? (
            <Text style={[s.resultLine, { marginTop: 8 }]}>Tip: regenerating invalidates the old token — update it in Soro too.</Text>
          ) : null}
        </View>

        {/* ── Email replies → chat (Resend Inbound) ── */}
        <View style={s.card} data-testid="email-replies-card">
          <Text style={s.sectionTitle}>Email replies → chat</Text>
          <Text style={s.sectionNote}>
            When a client answers a chat email with "Reply", the answer is saved into the site chat so you see it in Users → Message.
            Uses Resend Inbound (needs the Resend API key saved above).
          </Text>
          {emailReplies?.configured ? (
            <Text style={[s.resultLine, { color: '#16a34a', fontWeight: '700' }]} data-testid="email-replies-status">
              ✓ Connected — reply address: {emailReplies.reply_address}
            </Text>
          ) : (
            <Text style={s.resultLine} data-testid="email-replies-status">Not connected yet.</Text>
          )}
          {emailReplies?.configured && emailReplies?.webhook_id ? (
            <Text style={[s.resultLine, { color: '#16a34a' }]}>✓ Webhook registered</Text>
          ) : null}
          <TouchableOpacity
            style={[s.testBtn, { backgroundColor: '#2563eb' }, repliesBusy && { opacity: 0.5 }]}
            onPress={setupEmailReplies}
            disabled={repliesBusy}
            data-testid="email-replies-setup-btn"
          >
            {repliesBusy ? <ActivityIndicator color="#fff" /> : <Text style={s.testBtnText}>{emailReplies?.configured ? 'Re-check connection' : 'Connect email replies to chat'}</Text>}
          </TouchableOpacity>
        </View>

        <TouchableOpacity style={[s.saveBtn, saving && { opacity: 0.5 }]} onPress={save} disabled={saving} data-testid="save-integrations-btn">
          {saving ? <ActivityIndicator color="#fff" /> : <Text style={s.saveBtnText}>Save all changes</Text>}
        </TouchableOpacity>
        <Text style={s.help}>
          🔒 Secret keys are stored only on the server. The UI shows only the last 4 characters. To replace a key — tap "Clear" and enter a new one.
        </Text>
      </ScrollView>
    </View>
  );
}

const s = StyleSheet.create({
  root: { flex: 1, backgroundColor: '#f9fafb' },
  center: { flex: 1, justifyContent: 'center', alignItems: 'center' },
  header: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingHorizontal: 16, paddingTop: 56, paddingBottom: 16, backgroundColor: '#fff', borderBottomWidth: 1, borderBottomColor: '#e5e7eb' },
  title: { fontSize: 18, fontWeight: '700', color: '#111827' },
  card: { backgroundColor: '#fff', borderRadius: 12, padding: 16, marginBottom: 16, borderWidth: 1, borderColor: '#e5e7eb' },
  sectionTitle: { fontSize: 16, fontWeight: '700', color: '#111827', marginBottom: 12 },
  sectionNote: { fontSize: 12.5, color: '#6b7280', lineHeight: 18, marginTop: -6, marginBottom: 12, backgroundColor: '#f9fafb', borderRadius: 8, padding: 10 },
  toggleRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', backgroundColor: '#f3f4f6', padding: 12, borderRadius: 8, marginBottom: 14 },
  toggleLabel: { flex: 1, fontSize: 14, fontWeight: '600', color: '#374151', marginRight: 12 },
  label: { fontSize: 13, fontWeight: '600', color: '#374151', marginBottom: 6 },
  input: { borderWidth: 1, borderColor: '#d1d5db', borderRadius: 8, paddingHorizontal: 12, paddingVertical: 10, fontSize: 14, backgroundColor: '#fff' },
  clearBtn: { marginTop: 6 },
  clearBtnText: { color: '#dc2626', fontSize: 12, fontWeight: '600' },
  saveBtn: { backgroundColor: '#2563eb', padding: 16, borderRadius: 10, alignItems: 'center', marginTop: 8 },
  saveBtnText: { color: '#fff', fontSize: 16, fontWeight: '700' },
  testBox: { marginTop: 8, paddingTop: 14, borderTopWidth: 1, borderTopColor: '#f3f4f6' },
  testBtn: { backgroundColor: '#0ea5e9', padding: 12, borderRadius: 8, alignItems: 'center', marginTop: 10 },
  testBtnText: { color: '#fff', fontSize: 14, fontWeight: '700' },
  resultBox: { marginTop: 12, padding: 12, borderRadius: 8, borderWidth: 1 },
  resultLine: { fontSize: 12, color: '#374151', marginTop: 3 },
  tgHint: { fontSize: 12, color: '#6b7280', marginBottom: 12, lineHeight: 18 },
  help: { fontSize: 12, color: '#6b7280', marginTop: 16, textAlign: 'center', lineHeight: 18 },
});
