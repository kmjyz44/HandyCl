import React, { useState } from 'react';
import {
  View,
  Text,
  ScrollView,
  TextInput,
  TouchableOpacity,
  StyleSheet,
  Image,
  Linking,
  ActivityIndicator,
  Platform,
} from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { useRouter } from 'expo-router';
import Head from 'expo-router/head';
import { SiteFooter } from '../components/SiteFooter';
import { COMPANY } from '../constants/company';
import { api } from '../utils/api';

const HELP_ITEMS = [
  'Minor drywall repairs',
  'Painting and touch-ups',
  'Furniture assembly',
  'Shelving and hardware installation',
  'Blinds and curtain installation',
  'Move-in and move-out maintenance',
  'General property maintenance',
];

const SERVICE_AREA =
  'Niles, Skokie, Glenview, Morton Grove, Park Ridge, Des Plaines and surrounding northern Chicago suburbs.';

export default function CorporatePage() {
  const router = useRouter();
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [company, setCompany] = useState('');
  const [message, setMessage] = useState('');
  const [sending, setSending] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const photoMail = `mailto:${COMPANY.emails[0]}?subject=${encodeURIComponent('Corporate maintenance request — photos')}`;

  const submit = async () => {
    setError(null);
    if (name.trim().length < 2) return setError('Please enter your name.');
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email.trim())) return setError('Please enter a valid email.');
    if (message.trim().length < 10) return setError('Please add a few details about your project (10+ characters).');

    try {
      setSending(true);
      await api.submitSupportRequest({
        name: name.trim(),
        email: email.trim(),
        subject: company.trim() ? `Corporate partnership — ${company.trim()}` : 'Corporate partnership request',
        message: message.trim(),
        category: 'corporate',
      });
      setSent(true);
      setName('');
      setEmail('');
      setCompany('');
      setMessage('');
    } catch (e: any) {
      setError(e?.response?.data?.detail || 'Could not send your message. Please try again or email us.');
    } finally {
      setSending(false);
    }
  };

  return (
    <View style={styles.container}>
      <Head>
        <title>For Property Managers — Ono-Fix</title>
        <meta
          name="description"
          content="Ono-Fix helps property managers, landlords and real estate professionals in Niles, Skokie, Glenview, Morton Grove, Park Ridge and Des Plaines with local handyman and home maintenance."
        />
        <link rel="canonical" href="https://ono-fix.com/corporate" />
        <meta name="robots" content="index, follow" />
      </Head>

      <View style={styles.header}>
        <TouchableOpacity onPress={() => router.back()} style={styles.back} data-testid="corporate-back">
          <Ionicons name="arrow-back" size={24} color="#111827" />
        </TouchableOpacity>
        <Text style={styles.title}>For Property Managers</Text>
      </View>

      <ScrollView contentContainerStyle={styles.content} data-testid="corporate-screen">
        <Image source={require('../assets/images/corp/property-managers.jpg')} style={styles.hero} />

        <Text style={styles.h1}>One Platform. Multiple Local Professionals.</Text>
        <Text style={styles.lead}>
          Managing rental properties takes time. Ono-Fix helps property managers, landlords and real estate
          professionals connect with local handyman and home maintenance professionals through one convenient
          platform.
        </Text>

        <Text style={styles.h2}>How We Can Help</Text>
        <View style={styles.list}>
          {HELP_ITEMS.map((item) => (
            <View key={item} style={styles.listRow}>
              <Ionicons name="checkmark-circle" size={18} color="#2563eb" />
              <Text style={styles.listText}>{item}</Text>
            </View>
          ))}
        </View>

        <Text style={styles.h2}>Our Service Area</Text>
        <Text style={styles.body}>{SERVICE_AREA}</Text>

        <Text style={styles.h2}>Let's Work Together</Text>
        <Text style={styles.body}>
          Looking for a local maintenance partner? Send us your project details and photos to discuss your
          maintenance needs.
        </Text>
        <Text style={styles.body}>Contact Ono-Fix today to discuss a potential partnership.</Text>

        <View style={styles.formCard}>
          <Text style={styles.formTitle}>Send your project details</Text>
          <Text style={styles.formHint}>
            Add photos: attach them to an email to{' '}
            <Text style={styles.mailLink} onPress={() => Linking.openURL(photoMail)}>
              {COMPANY.emails[0]}
            </Text>
            .
          </Text>

          {sent ? (
            <View style={styles.success} data-testid="corporate-success">
              <Ionicons name="checkmark-circle" size={22} color="#16a34a" />
              <Text style={styles.successText}>Thank you. Your message was sent. We will reply within one business day.</Text>
            </View>
          ) : (
            <>
              <Text style={styles.label}>Your name</Text>
              <TextInput
                style={styles.input}
                value={name}
                onChangeText={setName}
                placeholder="Jane Smith"
                placeholderTextColor="#9ca3af"
                testID="corporate-name"
              />

              <Text style={styles.label}>Email</Text>
              <TextInput
                style={styles.input}
                value={email}
                onChangeText={setEmail}
                placeholder="you@company.com"
                placeholderTextColor="#9ca3af"
                keyboardType="email-address"
                autoCapitalize="none"
                testID="corporate-email"
              />

              <Text style={styles.label}>Company (optional)</Text>
              <TextInput
                style={styles.input}
                value={company}
                onChangeText={setCompany}
                placeholder="Property management company"
                placeholderTextColor="#9ca3af"
                testID="corporate-company"
              />

              <Text style={styles.label}>Project details</Text>
              <TextInput
                style={[styles.input, styles.textarea]}
                value={message}
                onChangeText={setMessage}
                placeholder="How many units, what work is needed, and where."
                placeholderTextColor="#9ca3af"
                multiline
                numberOfLines={5}
                textAlignVertical="top"
                testID="corporate-message"
              />

              {error ? <Text style={styles.error}>{error}</Text> : null}

              <TouchableOpacity
                style={[styles.submit, sending && { opacity: 0.7 }]}
                onPress={submit}
                disabled={sending}
                data-testid="corporate-submit"
              >
                {sending ? (
                  <ActivityIndicator color="#fff" />
                ) : (
                  <>
                    <Ionicons name="send" size={16} color="#fff" />
                    <Text style={styles.submitText}>Send message</Text>
                  </>
                )}
              </TouchableOpacity>

              <Text style={styles.privacy}>
                We use your message only to answer your request. See our{' '}
                <Text style={styles.mailLink} onPress={() => router.push('/privacy' as any)}>
                  Privacy Policy
                </Text>
                .
              </Text>
            </>
          )}
        </View>

        <SiteFooter />
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#fff' },
  header: { flexDirection: 'row', alignItems: 'center', padding: 16, paddingTop: 52, borderBottomWidth: 1, borderBottomColor: '#e5e7eb' },
  back: { padding: 4, marginRight: 12 },
  title: { fontSize: 18, fontWeight: '700', color: '#111827' },
  content: { paddingBottom: 0 },
  hero: { width: '100%', height: Platform.OS === 'web' ? 320 : 200, backgroundColor: '#e5e7eb' },
  h1: { fontSize: 26, lineHeight: 34, fontWeight: '800', color: '#0f172a', paddingHorizontal: 20, paddingTop: 24 },
  lead: { fontSize: 15, lineHeight: 23, color: '#4b5563', paddingHorizontal: 20, paddingTop: 12 },
  h2: { fontSize: 19, fontWeight: '800', color: '#0f172a', paddingHorizontal: 20, paddingTop: 28 },
  body: { fontSize: 15, lineHeight: 23, color: '#4b5563', paddingHorizontal: 20, paddingTop: 8 },
  list: { paddingHorizontal: 20, paddingTop: 10, gap: 8 },
  listRow: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  listText: { fontSize: 15, color: '#374151', flex: 1 },
  formCard: { margin: 20, marginTop: 28, padding: 18, borderRadius: 16, backgroundColor: '#f8fafc', borderWidth: 1, borderColor: '#e2e8f0' },
  formTitle: { fontSize: 18, fontWeight: '800', color: '#0f172a' },
  formHint: { fontSize: 13, lineHeight: 19, color: '#64748b', marginTop: 6 },
  mailLink: { color: '#2563eb', fontWeight: '600' },
  label: { fontSize: 12, fontWeight: '700', color: '#475569', marginTop: 14, marginBottom: 6, textTransform: 'uppercase' },
  input: { backgroundColor: '#fff', borderWidth: 1, borderColor: '#cbd5e1', borderRadius: 10, paddingHorizontal: 12, paddingVertical: 11, fontSize: 15, color: '#111827' },
  textarea: { minHeight: 110 },
  error: { color: '#dc2626', fontSize: 13, marginTop: 12 },
  submit: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 8, backgroundColor: '#2563eb', borderRadius: 12, paddingVertical: 14, marginTop: 16 },
  submitText: { color: '#fff', fontSize: 15, fontWeight: '700' },
  success: { flexDirection: 'row', alignItems: 'flex-start', gap: 8, backgroundColor: '#f0fdf4', borderWidth: 1, borderColor: '#bbf7d0', borderRadius: 12, padding: 14, marginTop: 14 },
  successText: { color: '#166534', fontSize: 14, lineHeight: 20, flex: 1 },
  privacy: { fontSize: 12, color: '#94a3b8', marginTop: 14, lineHeight: 17 },
});
