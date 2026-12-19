import axios from 'axios';
import { Platform } from 'react-native';

const API_URL =
  (process.env.EXPO_PUBLIC_API_URL || '').replace(/\/$/, '') ||
  'https://backend-production-a461.up.railway.app';

export const BACKEND_BASE_URL = API_URL;

const client = axios.create({
  baseURL: `${API_URL}/api`,
  headers: { 'Content-Type': 'application/json' },
  timeout: 60000, // 60s — base64 image uploads can take longer on slow mobile networks
});

client.interceptors.request.use((config) => {
  let token: string | null = null;

  if (Platform.OS === 'web') {
    token = localStorage.getItem('session_token');
  }

  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }

  return config;
});

export const api = {
  getMe: async () => {
    const res = await client.get('/auth/me');
    return res.data;
  },

  login: async (data: any) => {
    const res = await client.post('/auth/login', data);
    return res.data;
  },

  register: async (data: any) => {
    const res = await client.post('/auth/register', data);
    return res.data;
  },

  passwordRecoveryRequest: async (data: { email: string }) => {
    const res = await client.post('/auth/password-recovery/request', data);
    return res.data;
  },

  passwordRecoveryVerify: async (data: { email: string; code: string; new_password: string }) => {
    const res = await client.post('/auth/password-recovery/verify', data);
    return res.data;
  },

  verifyEmail: async (data: { email: string; code: string }) => {
    const res = await client.post('/auth/verify-email', data);
    return res.data;
  },

  resendVerification: async (data: { email: string }) => {
    const res = await client.post('/auth/resend-verification', data);
    return res.data;
  },

  sendPhoneCode: async (data?: { phone?: string; sms_consent?: boolean; consent_version?: string; consent_text?: string }) => {
    const res = await client.post('/auth/send-phone-code', data || {});
    return res.data;
  },

  verifyPhone: async (data: { code: string }) => {
    const res = await client.post('/auth/verify-phone', data);
    return res.data;
  },

  logout: async () => {
    const res = await client.post('/auth/logout');
    return res.data;
  },

  // User Profile
  updateProfile: async (data: any) => {
    const res = await client.put('/users/profile', data);
    return res.data;
  },

  updateProfilePhoto: async (picture: string) => {
    const res = await client.put('/users/profile/photo', { picture });
    return res.data;
  },

  // Payment Methods
  getPaymentMethods: async () => {
    const res = await client.get('/users/payment-methods');
    return res.data;
  },

  addPaymentMethod: async (data: any) => {
    const res = await client.post('/users/payment-methods', data);
    return res.data;
  },

  deletePaymentMethod: async (id: string) => {
    const res = await client.delete(`/users/payment-methods/${id}`);
    return res.data;
  },

  // Saved Addresses
  getSavedAddresses: async () => {
    const res = await client.get('/users/saved-addresses');
    return res.data;
  },

  addSavedAddress: async (data: any) => {
    const res = await client.post('/users/saved-addresses', data);
    return res.data;
  },

  deleteSavedAddress: async (id: string) => {
    const res = await client.delete(`/users/saved-addresses/${id}`);
    return res.data;
  },

  // Executor Profile
  getMyExecutorProfile: async () => {
    const res = await client.get('/profile/executor');
    return res.data;
  },

  updateExecutorProfile: async (data: any) => {
    const res = await client.put('/profile/executor', data);
    return res.data;
  },

  createExecutorProfile: async (data: any) => {
    const res = await client.post('/profile/executor', data);
    return res.data;
  },

  // Reviews
  getProviderReviews: async (providerId: string) => {
    const res = await client.get(`/reviews/provider/${providerId}`);
    return res.data;
  },

  createReview: async (data: { booking_id: string; rating: number; comment?: string; tip_amount?: number }) => {
    const res = await client.post('/reviews', data);
    return res.data;
  },

  // Bookings
  getBookings: async () => {
    const res = await client.get('/bookings');
    return res.data;
  },

  // Services
  getServices: async (category?: string) => {
    const res = await client.get('/services', { params: category ? { category } : {} });
    return res.data;
  },

  getCategories: async () => {
    const res = await client.get('/categories');
    return res.data;
  },

  getCategoryOne: async (id: string) => {
    const res = await client.get(`/categories/${id}`);
    return res.data;
  },

  adminGetCategories: async () => {
    const res = await client.get('/admin/categories');
    return res.data;
  },

  adminGetCategoryOne: async (id: string) => {
    const res = await client.get(`/admin/categories/${id}`);
    return res.data;
  },

  adminGetIntegrationKeys: async () => {
    const res = await client.get('/admin/integration-keys');
    return res.data;
  },

  adminUpdateIntegrationKeys: async (data: Record<string, any>) => {
    const res = await client.put('/admin/integration-keys', data);
    return res.data;
  },

  adminGetEmailRepliesStatus: async () => {
    const res = await client.get('/admin/email-replies/status');
    return res.data;
  },

  adminSetupEmailReplies: async () => {
    const res = await client.post('/admin/email-replies/setup', {});
    return res.data;
  },

  adminTestSms: async (phone: string) => {
    const res = await client.post('/admin/test-sms', { phone });
    return res.data;
  },

  adminTelegramSetup: async (baseUrl: string) => {
    const res = await client.post('/admin/telegram/setup', { base_url: baseUrl });
    return res.data;
  },

  adminTelegramStatus: async () => {
    const res = await client.get('/admin/telegram/status');
    return res.data;
  },

  adminTelegramLinkForUser: async (userId: string) => {
    const res = await client.post(`/admin/telegram/link/${userId}`);
    return res.data;
  },

  getWelcomeEmails: async () => {
    const res = await client.get('/admin/welcome-emails');
    return res.data;
  },

  updateWelcomeEmails: async (payload: any) => {
    const res = await client.put('/admin/welcome-emails', payload);
    return res.data;
  },

  testWelcomeEmail: async (role: string) => {
    const res = await client.post('/admin/welcome-emails/test', { role });
    return res.data;
  },

  adminSendWelcomeToUser: async (userId: string) => {
    const res = await client.post(`/admin/users/${userId}/send-welcome`);
    return res.data;
  },

  getHeroSlides: async () => {
    const res = await client.get('/hero-slides');
    return res.data;
  },
  adminGetUnpaidClients: async () => {
    const res = await client.get('/admin/unpaid-clients');
    return res.data;
  },
  adminGetPaidByAdmin: async () => {
    const res = await client.get('/admin/paid-by-admin');
    return res.data;
  },
  adminMarkPaid: async (kind: string, id: string, note?: string) => {
    const res = await client.post('/admin/unpaid/mark-paid', { kind, id, note });
    return res.data;
  },
  adminPaymentUnblock: async (userId: string) => {
    const res = await client.post(`/admin/users/${userId}/payment-unblock`);
    return res.data;
  },
  adminGetHeroSlides: async () => {
    const res = await client.get('/admin/hero-slides');
    return res.data;
  },
  adminCreateHeroSlide: async (data: Record<string, any>) => {
    const res = await client.post('/admin/hero-slides', data);
    return res.data;
  },
  adminUpdateHeroSlide: async (id: string, data: Record<string, any>) => {
    const res = await client.put(`/admin/hero-slides/${id}`, data);
    return res.data;
  },
  adminDeleteHeroSlide: async (id: string) => {
    const res = await client.delete(`/admin/hero-slides/${id}`);
    return res.data;
  },

  getSearchAnalytics: async (days: number = 30) => {
    const res = await client.get('/admin/search-analytics', { params: { days } });
    return res.data;
  },

  telegramLinkStart: async () => {
    const res = await client.post('/telegram/link/start');
    return res.data;
  },

  telegramLinkStatus: async () => {
    const res = await client.get('/telegram/link/status');
    return res.data;
  },

  telegramUnlink: async () => {
    const res = await client.post('/telegram/unlink');
    return res.data;
  },

  getNotificationPrefs: async () => {
    const res = await client.get('/users/notification-prefs');
    return res.data;
  },

  updateNotificationPrefs: async (data: Record<string, boolean>) => {
    const res = await client.put('/users/notification-prefs', data);
    return res.data;
  },

  getServiceArea: async () => {
    const res = await client.get('/service-area');
    return res.data;
  },

  adminGetServiceArea: async () => {
    const res = await client.get('/admin/service-area');
    return res.data;
  },

  adminUpdateServiceArea: async (data: Record<string, any>) => {
    const res = await client.put('/admin/service-area', data);
    return res.data;
  },

  adminGetCoverage: async (category?: string) => {
    const res = await client.get('/admin/coverage', { params: category ? { category } : {} });
    return res.data;
  },

  adminGetSmsConsents: async (q?: string) => {
    const res = await client.get('/admin/sms-consents', { params: q ? { q } : {} });
    return res.data;
  },

  addToWaitlist: async (data: Record<string, any>) => {
    const res = await client.post('/waitlist', data);
    return res.data;
  },

  adminGetWaitlist: async () => {
    const res = await client.get('/admin/waitlist');
    return res.data;
  },

  createCategory: async (data: { name: string; category_id?: string; description?: string; icon?: string; image?: string; parent_id?: string | null; commission_rate?: number; recommended_price?: number }) => {
    const res = await client.post('/admin/categories', data);
    return res.data;
  },

  updateCategory: async (id: string, data: { name?: string; description?: string; icon?: string; image?: string; parent_id?: string | null; commission_rate?: number; recommended_price?: number; is_active?: boolean }) => {
    const res = await client.put(`/admin/categories/${id}`, data);
    return res.data;
  },

  deleteCategory: async (id: string, hard: boolean = false) => {
    const res = await client.delete(`/admin/categories/${id}`, { params: { hard } });
    return res.data;
  },

  // Executors
  getExecutors: async () => {
    const res = await client.get('/executors');
    // Backend returns { executors: [...], total: N } or plain array
    if (Array.isArray(res.data)) return res.data;
    if (res.data?.executors) return res.data.executors;
    return [];
  },

  getExecutorsByService: async (params: any) => {
    const res = await client.get('/executors/by-service', { params });
    return res.data;
  },

  getExecutorsBySkill: async (params: { skill?: string; category?: string; city?: string; lat?: number; lng?: number; date?: string; timeFrom?: string }) => {
    try {
      // Use the full by-service endpoint which supports skill + location + availability filtering
      const queryParams: Record<string, any> = {};
      if (params.skill) queryParams.service_name = params.skill;
      if (params.category) queryParams.category = params.category;
      if (params.city) queryParams.city = params.city;
      if (params.lat != null) queryParams.lat = params.lat;
      if (params.lng != null) queryParams.lng = params.lng;
      // Availability is filtered on the backend (avoids client timezone bugs).
      if (params.date) queryParams.date = params.date;
      if (params.timeFrom) queryParams.time = params.timeFrom;
      const res = await client.get('/executors/by-service', { params: queryParams });
      const list = Array.isArray(res.data) ? res.data : (res.data?.executors || []);
      return list;
    } catch {
      // On error return empty list (do NOT fallback to all executors — would ignore city filter)
      return [];
    }
  },

  getExecutorById: async (id: string) => {
    const res = await client.get(`/executors/${id}`);
    return res.data;
  },

  analyzeTaskPhoto: async (payload: { image_base64?: string; images?: string[]; city?: string }) => {
    const res = await client.post('/ai/analyze-task-photo', payload);
    return res.data;
  },

  // Executor profile (used by /executor/[id].tsx)
  getExecutorProfile: async (id: string) => {
    const res = await client.get(`/profile/executor/${id}`);
    return res.data;
  },

  getExecutorAvailability: async (id: string) => {
    try {
      const res = await client.get(`/executors/${id}/availability`);
      if (Array.isArray(res.data)) return res.data;
      return res.data?.availability || res.data?.slots || [];
    } catch {
      return [];
    }
  },

  adminGetAvailability: async (id: string) => {
    const res = await client.get(`/admin/availability/${id}`);
    return res.data; // { executor, slots }
  },

  getOnboardingStatus: async () => {
    const res = await client.get('/provider/onboarding-status');
    return res.data;
  },

  adminGetClientDetail: async (id: string) => {
    const res = await client.get(`/admin/users/${id}/client-detail`);
    return res.data;
  },

  adminUpdateUserEmail: async (id: string, email: string) => {
    const res = await client.put(`/admin/users/${id}/profile`, null, { params: { email } });
    return res.data;
  },

  adminGetSoro: async () => {
    const res = await client.get('/admin/integrations/soro');
    return res.data;
  },
  adminRotateSoroToken: async () => {
    const res = await client.post('/admin/integrations/soro/token');
    return res.data;
  },
  getSoroEmbed: async () => {
    const res = await client.get('/integrations/soro/embed');
    return res.data;
  },
  adminSetSoroEmbed: async (embed_url: string) => {
    const res = await client.put('/admin/integrations/soro/embed', { embed_url });
    return res.data;
  },
  adminSetSoroRss: async (rss_url: string) => {
    const res = await client.put('/admin/integrations/soro/rss', { rss_url });
    return res.data;
  },
  adminSyncSoroRss: async (rss_url?: string) => {
    const res = await client.post('/admin/integrations/soro/sync-rss', rss_url ? { rss_url } : {});
    return res.data;
  },

  getExecutorPricing: async (id: string) => {
    try {
      const res = await client.get(`/executors/${id}/pricing`);
      return res.data;
    } catch {
      return null;
    }
  },

  // Alias used by executors.tsx
  getAvailableExecutors: async (params?: any) => {
    try {
      const res = await client.get('/executors/available', { params });
      return res.data; // { executors: [...] }
    } catch {
      // Fallback to /executors
      const res = await client.get('/executors', { params });
      if (Array.isArray(res.data)) return { executors: res.data };
      return res.data;
    }
  },

  getAllExecutors: async () => {
    const res = await client.get('/executors');
    if (Array.isArray(res.data)) return res.data;
    if (res.data?.executors) return res.data.executors;
    return [];
  },

  // Single booking
  getBooking: async (id: string) => {
    const res = await client.get(`/bookings/${id}`);
    return res.data;
  },

  // Single service
  getService: async (id: string) => {
    try {
      const res = await client.get(`/services/${id}`);
      return res.data;
    } catch {
      return null;
    }
  },

  // Favorites
  getFavoriteExecutors: async () => {
    try {
      const res = await client.get('/client/favorites');
      return res.data?.favorites || res.data || [];
    } catch {
      // Fallback: store favorites in localStorage on web
      if (typeof localStorage !== 'undefined') {
        const stored = localStorage.getItem('favorite_executors');
        return stored ? JSON.parse(stored) : [];
      }
      return [];
    }
  },

  addFavoriteExecutor: async (executor: any) => {
    try {
      const res = await client.post('/client/favorites', { executor_id: executor.user_id || executor.id });
      return res.data;
    } catch {
      // Fallback: store in localStorage
      if (typeof localStorage !== 'undefined') {
        const stored = localStorage.getItem('favorite_executors');
        const favs = stored ? JSON.parse(stored) : [];
        const id = executor.user_id || executor.id;
        if (!favs.find((f: any) => (f.user_id || f.id) === id)) {
          favs.push(executor);
          localStorage.setItem('favorite_executors', JSON.stringify(favs));
        }
      }
      return { ok: true };
    }
  },

  removeFavoriteExecutor: async (executorId: string) => {
    try {
      const res = await client.delete(`/client/favorites/${executorId}`);
      return res.data;
    } catch {
      // Fallback: remove from localStorage
      if (typeof localStorage !== 'undefined') {
        const stored = localStorage.getItem('favorite_executors');
        const favs = stored ? JSON.parse(stored) : [];
        const updated = favs.filter((f: any) => (f.user_id || f.id) !== executorId);
        localStorage.setItem('favorite_executors', JSON.stringify(updated));
      }
      return { ok: true };
    }
  },

  // Bookings (client)
  createBooking: async (data: any) => {
    // Map our category IDs to backend ServiceCategory enum values
    const categoryMap: Record<string, string> = {
      assembly: 'handyman_assembly',
      cleaning: 'cleaning_regular',
      repair: 'handyman_carpentry',
      moving: 'moving_local',
      outdoor: 'gardening',
      personal: 'other',
      it_tech: 'other',
      events: 'other',
      other: 'other',
    };
    const payload = {
      ...data,
      category: categoryMap[data.category] || data.category || undefined,
    };
    try {
      const res = await client.post('/bookings', payload);
      return res.data;
    } catch (err: any) {
      // If backend returns non-JSON 500, throw a readable error
      const msg = err?.response?.data?.detail || err?.response?.data || err?.message || 'Server error';
      throw new Error(typeof msg === 'string' ? msg : JSON.stringify(msg));
    }
  },

  getClientBookings: async () => {
    const res = await client.get('/bookings');
    return res.data;
  },

  cancelBooking: async (id: string) => {
    const res = await client.post(`/bookings/${id}/cancel`);
    return res.data;
  },

  // Tasks (provider)
  getAvailableTasks: async () => {
    try {
      // Correct endpoint: /api/tasker/available-tasks
      const res = await client.get('/tasker/available-tasks');
      return Array.isArray(res.data) ? res.data : (res.data?.tasks ?? []);
    } catch {
      return [];
    }
  },

  getTasks: async () => {
    try {
      // /api/provider/tasks returns { tasks: [...], commission_percent: N }
      const res = await client.get('/provider/tasks');
      return Array.isArray(res.data) ? res.data : (res.data?.tasks ?? []);
    } catch {
      return [];
    }
  },

  getTask: async (id: string) => {
    const res = await client.get(`/tasks/${id}`);
    return res.data;
  },

  onTheWayTask: async (id: string) => {
    // Use generic endpoint which resolves by booking_id too
    try {
      const res = await client.post(`/tasks/${id}/on-the-way`);
      return res.data;
    } catch {
      const res = await client.post(`/tasker/tasks/${id}/on-the-way`);
      return res.data;
    }
  },

  // Notifications
  getNotifications: async (unreadOnly = false, limit = 50) => {
    const res = await client.get('/notifications', { params: { unread_only: unreadOnly, limit } });
    return res.data;
  },

  getUnreadNotificationCount: async () => {
    const res = await client.get('/notifications/unread-count');
    return res.data;
  },

  markNotificationRead: async (id: string) => {
    const res = await client.put(`/notifications/${id}/read`);
    return res.data;
  },

  markAllNotificationsRead: async () => {
    const res = await client.put('/notifications/read-all');
    return res.data;
  },

  // Web Push (browser only)
  getVapidPublicKey: async () => {
    const res = await client.get('/push/vapid-public-key');
    return res.data;
  },
  subscribeWebPush: async (data: any) => {
    const res = await client.post('/push/subscribe', data);
    return res.data;
  },
  unsubscribeWebPush: async (data: any) => {
    const res = await client.delete('/push/subscribe', { data });
    return res.data;
  },
  testPush: async () => {
    const res = await client.post('/push/test');
    return res.data;
  },

  // Blog / Community feed
  listBlogPosts: async (params?: { limit?: number; offset?: number; category?: string; author_id?: string }) => {
    const res = await client.get('/blog/posts', { params });
    return res.data;
  },
  createBlogPost: async (data: { title: string; description: string; images?: string[]; tags?: string[]; category?: string; booking_id?: string }) => {
    const res = await client.post('/blog/posts', data);
    return res.data;
  },
  updateBlogPost: async (id: string, data: { title?: string; description?: string; images?: string[]; tags?: string[]; category?: string }) => {
    const res = await client.put(`/blog/posts/${id}`, data);
    return res.data;
  },
  pinBlogPost: async (id: string) => {
    const res = await client.post(`/blog/posts/${id}/pin`);
    return res.data;
  },
  getBlogPost: async (id: string) => {
    const res = await client.get(`/blog/posts/${id}`);
    return res.data;
  },
  toggleBlogLike: async (id: string) => {
    const res = await client.post(`/blog/posts/${id}/like`);
    return res.data;
  },
  addBlogComment: async (id: string, text: string) => {
    const res = await client.post(`/blog/posts/${id}/comments`, { text });
    return res.data;
  },
  deleteBlogPost: async (id: string) => {
    const res = await client.delete(`/blog/posts/${id}`);
    return res.data;
  },

  // Multi-method payments
  getPaymentMethods: async () => {
    const res = await client.get('/payments/methods');
    return res.data;
  },
  getManualInstructions: async (bookingId: string, method: string) => {
    const res = await client.get('/payments/manual-instructions', { params: { booking_id: bookingId, method } });
    return res.data;
  },
  finixOnboardExecutor: async (data?: { user_id?: string }) => {
    const res = await client.post('/payments/finix/onboard-executor', data || {});
    return res.data;
  },
  finixExecutorStatus: async () => {
    const res = await client.get('/payments/finix/executor-status');
    return res.data;
  },
  finixCharge: async (data: { booking_id: string; source: string }) => {
    const res = await client.post('/payments/finix/charge', data);
    return res.data;
  },
  getPaymentStats: async (params?: { year?: number; month?: number; sort?: string }) => {
    const res = await client.get('/admin/payment-stats', { params });
    return res.data;
  },
  confirmManualPayment: async (data: { booking_id: string; method: string; note?: string; tip_amount?: number }) => {
    const res = await client.post('/payments/manual-confirm', data);
    return res.data;
  },
  executorConfirmPayment: async (data: { booking_id: string; action: 'confirm' | 'reject' }) => {
    const res = await client.post('/payments/executor-confirm', data);
    return res.data;
  },
  adminListPendingPayments: async () => {
    const res = await client.get('/admin/payments/pending');
    return res.data;
  },
  adminVerifyPayment: async (transactionId: string, action: 'approve' | 'reject') => {
    const res = await client.post(`/admin/payments/${transactionId}/verify`, { action });
    return res.data;
  },
  getPaymentReminders: async () => {
    const res = await client.get('/payments/reminders');
    return res.data;
  },
  createSessionFromOAuth: async (sessionId: string) => {
    const res = await client.post('/auth/session', null, {
      headers: { 'X-Session-ID': sessionId },
    });
    return res.data;
  },
  verifyManualPayment: async (transactionId: string, action: 'approve' | 'reject') => {
    const res = await client.post(`/admin/payments/${transactionId}/verify`, { action });
    return res.data;
  },
  listPendingManualPayments: async () => {
    const res = await client.get('/admin/payments/pending');
    return res.data;
  },
  // Provider payout contacts (PayPal/Zelle/Venmo handles)
  getTaskerPayoutContacts: async () => {
    const res = await client.get('/tasker/payout-contacts');
    return res.data;
  },
  updateTaskerPayoutContacts: async (data: { payout_name?: string; paypal_email?: string; zelle_handle?: string; venmo_handle?: string }) => {
    const res = await client.put('/tasker/payout-contacts', data);
    return res.data;
  },

  // Help Center / Support
  getFaq: async () => {
    const res = await client.get('/help/faq');
    return res.data;
  },
  getSupportInfo: async () => {
    const res = await client.get('/help/support-info');
    return res.data;
  },
  getAdminContact: async () => {
    const res = await client.get('/help/admin-contact');
    return res.data;
  },
  // Direct user-to-user messages (used for support chat with admin)
  getDirectMessages: async (withUserId: string) => {
    const res = await client.get('/messages', { params: { with_user_id: withUserId } });
    return res.data;
  },
  sendDirectMessage: async (toUserId: string, message: string) => {
    const res = await client.post('/messages', { to_user_id: toUserId, text: message });
    return res.data;
  },
  submitSupportRequest: async (data: { name: string; email: string; subject?: string; message: string; category?: string }) => {
    const res = await client.post('/help/support-request', data);
    return res.data;
  },
  listSupportRequests: async (params?: { status?: string; limit?: number; offset?: number }) => {
    const res = await client.get('/admin/support-requests', { params });
    return res.data;
  },
  updateSupportRequest: async (id: string, payload: { status?: string; notes?: string }) => {
    const res = await client.put(`/admin/support-requests/${id}`, payload);
    return res.data;
  },
  // Support inbox alert channels (email / push / telegram)
  getSupportNotify: async () => {
    const res = await client.get('/admin/support-notify');
    return res.data;
  },
  updateSupportNotify: async (data: { email?: boolean; push?: boolean; telegram?: boolean; email_address?: string }) => {
    const res = await client.put('/admin/support-notify', data);
    return res.data;
  },
  testSupportNotify: async () => {
    const res = await client.post('/admin/support-notify/test', {});
    return res.data;
  },

  // Tasks
  getProviderTasks: async () => {
    const res = await client.get('/provider/tasks');
    return res.data;
  },

  acceptTask: async (id: string) => {
    const res = await client.post(`/tasks/${id}/accept`);
    return res.data;
  },

  declineTask: async (id: string, reason: string) => {
    const res = await client.post(`/tasks/${id}/decline`, null, { params: { reason } });
    return res.data;
  },

  startTask: async (id: string) => {
    const res = await client.post(`/tasks/${id}/start`);
    return res.data;
  },

  scheduleTask: async (id: string, data: { date?: string; start_time: string; duration_hours: number }) => {
    const res = await client.post(`/tasks/${id}/schedule`, data);
    return res.data;
  },

  completeTask: async (id: string, data: any) => {
    const res = await client.post(`/tasks/${id}/complete`, data);
    return res.data;
  },
  confirmCompletion: async (id: string) => {
    const res = await client.post(`/tasks/${id}/confirm-completion`, {});
    return res.data;
  },
  payTask: async (id: string, data: { payment_method: string }) => {
    const res = await client.post(`/tasks/${id}/pay`, data);
    return res.data;
  },
  startStripeCheckout: async (bookingId: string) => {
    // Returns { url, session_id } — caller redirects browser to `url`
    const res = await client.post('/payments/checkout', { booking_id: bookingId });
    return res.data;
  },
  getPaymentStatus: async (sessionId: string) => {
    const res = await client.get(`/payments/status/${sessionId}`);
    return res.data;
  },
  getTaskMessages: async (taskId: string) => {
    const res = await client.get(`/tasks/${taskId}/messages`);
    return res.data;
  },
  sendTaskMessage: async (taskId: string, text: string, imageUrl?: string) => {
    const res = await client.post(`/tasks/${taskId}/messages`, { text, image_url: imageUrl || undefined });
    return res.data;
  },
  // Moderator management
  getModerators: async () => {
    const res = await client.get('/admin/moderators');
    return res.data;
  },
  setModerator: async (userId: string) => {
    const res = await client.post(`/admin/users/${userId}/set-moderator`);
    return res.data;
  },
  changeUserRole: async (userId: string, role: string) => {
    const res = await client.put(`/admin/users/${userId}/role`, { role });
    return res.data;
  },
  removeModerator: async (userId: string) => {
    const res = await client.post(`/admin/users/${userId}/remove-moderator`);
    return res.data;
  },
  updateModeratorModules: async (userId: string, modules: string[]) => {
    const res = await client.put(`/admin/users/${userId}/moderator-modules`, modules);
    return res.data;
  },
  getAvailableModules: async () => {
    const res = await client.get('/admin/available-modules');
    return res.data;
  },

  // Messages
  getConversations: async () => {
    const res = await client.get('/conversations');
    return res.data;
  },

  getConversationMessages: async (userId: string, limit = 100) => {
    const res = await client.get(`/conversations/${userId}`, { params: { limit } });
    return res.data;
  },

  sendMessage: async (data: any) => {
    const res = await client.post('/messages', data);
    return res.data;
  },

  // Availability
  getMyAvailability: async () => {
    const res = await client.get('/availability');
    return res.data;
  },

  createAvailabilitySlot: async (data: any) => {
    const res = await client.post('/availability', data);
    return res.data;
  },

  copyAvailabilityWeek: async (fromDate: string) => {
    const res = await client.post('/availability/copy-week', { from_date: fromDate });
    return res.data;
  },

  updateAvailabilitySlot: async (id: string, data: any) => {
    const res = await client.put(`/availability/${id}`, data);
    return res.data;
  },

  deleteAvailabilitySlot: async (id: string) => {
    const res = await client.delete(`/availability/${id}`);
    return res.data;
  },

  // Earnings
  getEarnings: async () => {
    const res = await client.get('/earnings');
    return res.data;
  },

  getEarningsHistory: async (limit: number = 365) => {
    const res = await client.get('/earnings/history', { params: { limit } });
    return res.data;
  },

  // Returns a Blob (PDF). type: 'monthly' | 'yearly' | 'tax'; month: 'YYYY-MM' (for monthly); year: 'YYYY' (for yearly/tax)
  downloadEarningsReport: async (params: { type: 'monthly' | 'yearly' | 'tax'; month?: string; year?: string }) => {
    const res = await client.get('/earnings/report', { params, responseType: 'blob' });
    return res.data as Blob;
  },

  getMyPayouts: async () => {
    const res = await client.get('/tasker/payouts');
    return res.data;
  },

  getPayoutAccounts: async () => {
    const res = await client.get('/tasker/payout-accounts');
    return res.data;
  },

  createPayoutAccount: async (data: any) => {
    const res = await client.post('/tasker/payout-accounts', data);
    return res.data;
  },

  deletePayoutAccount: async (id: string) => {
    const res = await client.delete(`/tasker/payout-accounts/${id}`);
    return res.data;
  },

  setDefaultPayoutAccount: async (id: string) => {
    const res = await client.post(`/tasker/payout-accounts/${id}/default`);
    return res.data;
  },

  // Stripe Connect (executor onboarding for auto-payouts)
  stripeConnectOnboard: async () => {
    const res = await client.post('/tasker/stripe-connect/onboard');
    return res.data;  // { url, account_id }
  },
  stripeConnectStatus: async () => {
    const res = await client.get('/tasker/stripe-connect/status');
    return res.data;
  },
  stripeConnectDashboardLink: async () => {
    const res = await client.post('/tasker/stripe-connect/dashboard-link');
    return res.data;
  },

  // Admin
  getAdminDashboard: async () => {
    const res = await client.get('/admin/dashboard');
    return res.data;
  },

  getSettings: async () => {
    const res = await client.get('/admin/settings');
    return res.data;
  },

  updateSettings: async (data: any) => {
    const res = await client.put('/admin/settings', data);
    return res.data;
  },

  getExecutorSchedule: async (id: string, days = 14) => (await client.get(`/executors/${id}/schedule`, { params: { days } })).data,
  getPhotoOptimizeStatus: async () => (await client.get('/admin/migrate-images')).data,
  runPhotoOptimize: async () => (await client.post('/admin/migrate-images')).data,
  setPhotoStorage: async (enabled: boolean) => (await client.put('/admin/photo-storage', { enabled })).data,

  updateAdminSettings: async (data: any) => {
    const res = await client.put('/admin/settings/features', data);
    return res.data;
  },

  getUsers: async (role?: string) => {
    const res = await client.get('/admin/users', { params: role ? { role } : {} });
    return res.data;
  },

  blockUser: async (userId: string, reason: string, durationHours?: number) => {
    const res = await client.post(`/admin/users/${userId}/block`, { reason, duration_hours: durationHours ?? null });
    return res.data;
  },

  unblockUser: async (userId: string) => {
    const res = await client.post(`/admin/users/${userId}/unblock`);
    return res.data;
  },

  deleteUser: async (userId: string) => {
    const res = await client.delete(`/admin/users/${userId}`);
    return res.data;
  },

  // Create client task (booking) - used by create-task.tsx
  createClientTask: async (data: {
    category: string;
    title: string;
    description: string;
    address: string;
    scheduled_date?: string;
    scheduled_time?: string;
    estimated_hours?: number;
    photos?: string[];
    allow_offers?: boolean;
  }) => {
    // Limit photos to avoid payload too large (max 3 photos, each stripped of data: prefix)
    const safePhotos = data.photos
      ? data.photos.slice(0, 3).map(p => {
          // Strip data:image/...;base64, prefix if present
          const b64 = p.includes(',') ? p.split(',')[1] : p;
          // Truncate if > 500KB base64 (~375KB binary)
          return b64.length > 700000 ? b64.slice(0, 700000) : b64;
        })
      : undefined;
    const payload = {
      title: data.title,
      description: data.description,
      category: data.category,
      address: data.address,
      date: data.scheduled_date || undefined,
      time: data.scheduled_time || undefined,
      estimated_hours: data.estimated_hours,
      problem_photos: safePhotos,
      allow_offers: data.allow_offers ?? true,
    };
    try {
      const res = await client.post('/bookings', payload);
      return res.data;
    } catch (err: any) {
      const msg = err?.response?.data?.detail || err?.response?.data || err?.message || 'Server error';
      throw new Error(typeof msg === 'string' ? msg : JSON.stringify(msg));
    }
  },

  // Client invoices
  getClientInvoices: async () => {
    const res = await client.get('/client/invoices');
    return res.data;
  },

  // Account management
  deleteAccount: async () => {
    const res = await client.delete('/users/me');
    return res.data;
  },

  sendSupportMessage: async (data: { email: string; message: string }) => {
    const res = await client.post('/support/message', data).catch(() => ({ data: { ok: true } }));
    return res.data;
  },
  // Admin task management
  adminGetTasks: async (params?: { status?: string; provider_id?: string; client_id?: string; category?: string; limit?: number; skip?: number }) => {
    const res = await client.get('/admin/tasks', { params });
    return res.data;
  },
  adminDeleteTask: async (taskId: string) => {
    const res = await client.delete(`/admin/tasks/${taskId}`);
    return res.data;
  },
  adminChangeTaskStatus: async (taskId: string, status: string, actualHours?: number, finalPrice?: number) => {
    const res = await client.patch(`/admin/tasks/${taskId}/status`, null, {
      params: { status, ...(actualHours != null ? { actual_hours: actualHours } : {}), ...(finalPrice != null ? { final_price: finalPrice } : {}) }
    });
    return res.data;
  },
  adminUpdateTask: async (taskId: string, data: { actual_hours?: number; final_price?: number; notes?: string; provider_id?: string }) => {
    const res = await client.put(`/admin/tasks/${taskId}`, null, { params: data });
    return res.data;
  },
  adminBlockTask: async (taskId: string, blocked: boolean) => {
    const res = await client.post(`/admin/tasks/${taskId}/block`, null, { params: { blocked } });
    return res.data;
  },
  adminPaymentReminder: async (taskId: string) => {
    const res = await client.post(`/admin/tasks/${taskId}/payment-reminder`);
    return res.data;
  },
  getProviderPendingAlert: async () => {
    const res = await client.get('/provider/pending-alert');
    return res.data;
  },
  providerPause: async () => {
    const res = await client.post('/provider/pause');
    return res.data;
  },
  providerUnpause: async () => {
    const res = await client.post('/provider/unpause');
    return res.data;
  },

  // Provider stats
  getMyProviderStats: async () => {
    const res = await client.get('/provider/me/stats');
    return res.data;
  },

  // Unread messages count (for tab badge)
  getUnreadMessagesCount: async (): Promise<number> => {
    try {
      const res = await client.get('/messages/unread-count');
      return res.data?.unread_count ?? 0;
    } catch {
      return 0;
    }
  },

  // Mark all messages in a task as read
  markTaskMessagesRead: async (taskId: string): Promise<void> => {
    try {
      await client.post(`/tasks/${taskId}/messages/read`);
    } catch {}
  },

  // ─── Loyalty & Rewards ───────────────────────────────────────────
  getLoyaltyBalance: async () => {
    const res = await client.get('/loyalty/balance');
    return res.data;
  },
  getLoyaltyTransactions: async () => {
    const res = await client.get('/loyalty/transactions');
    return res.data;
  },
  getReferralStats: async () => {
    const res = await client.get('/loyalty/referrals/stats');
    return res.data;
  },
  generateReferralCode: async () => {
    const res = await client.post('/loyalty/referrals/generate');
    return res.data;
  },
  getGiftCardHistory: async () => {
    const res = await client.get('/loyalty/gift-cards/history');
    return res.data;
  },
  redeemGiftCard: async (value: number) => {
    const res = await client.post('/loyalty/gift-cards/redeem', { value });
    return res.data;
  },
  getEmailRecipients: async () => {
    const res = await client.get('/admin/email-recipients');
    return res.data;
  },
  adminSendEmail: async (data: {
    subject: string;
    body: string;
    recipient_type: 'custom' | 'users' | 'group';
    custom_emails?: string;
    user_ids?: string[];
    group?: 'all' | 'clients' | 'providers';
  }) => {
    const res = await client.post('/admin/send-email', data);
    return res.data;
  },
  getEmailCampaigns: async () => {
    const res = await client.get('/admin/email-campaigns');
    return res.data;
  },
  getProviderRanking: async () => {
    const res = await client.get('/provider/ranking');
    return res.data;
  },
  adminGetProviderRanking: async (userId: string) => {
    const res = await client.get(`/admin/providers/${userId}/ranking`);
    return res.data;
  },
  adminAdjustProviderRanking: async (userId: string, data: { hours: number; category?: string; reason?: string }) => {
    const res = await client.post(`/admin/providers/${userId}/ranking-adjust`, data);
    return res.data;
  },
  getSmsRecipients: async () => {
    const res = await client.get('/admin/sms-recipients');
    return res.data;
  },
  adminSendSms: async (data: {
    body: string;
    recipient_type: 'custom' | 'users' | 'group';
    custom_phones?: string;
    user_ids?: string[];
    group?: 'all' | 'clients' | 'providers';
  }) => {
    const res = await client.post('/admin/send-sms', data);
    return res.data;
  },
  getSmsCampaigns: async () => {
    const res = await client.get('/admin/sms-campaigns');
    return res.data;
  },
  adminListRedemptions: async (status?: string) => {
    const res = await client.get('/admin/loyalty/redemptions', { params: status ? { status } : {} });
    return res.data;
  },
  adminFulfillRedemption: async (cardId: string, data: { code: string; brand?: string; note?: string }) => {
    const res = await client.post(`/admin/loyalty/redemptions/${cardId}/fulfill`, data);
    return res.data;
  },
  adminRejectRedemption: async (cardId: string, reason?: string) => {
    const res = await client.post(`/admin/loyalty/redemptions/${cardId}/reject`, { reason });
    return res.data;
  },
  adminDownloadTermsPdf: async (userId: string) => {
    const res = await client.get(`/admin/users/${userId}/terms-pdf`, { responseType: 'blob' });
    return res.data;
  },
  adminDownloadProviderAgreementPdf: async (userId: string) => {
    const res = await client.get(`/admin/users/${userId}/provider-agreement-pdf`, { responseType: 'blob' });
    return res.data;
  },
  identityStart: async () => {
    const res = await client.post('/identity/start');
    return res.data;
  },
  identityStatus: async () => {
    const res = await client.get('/identity/status');
    return res.data;
  },
  adminVerifyIdentity: async (userId: string) => {
    const res = await client.post(`/admin/users/${userId}/verify-identity`);
    return res.data;
  },
  adminUnverifyIdentity: async (userId: string) => {
    const res = await client.post(`/admin/users/${userId}/unverify-identity`);
    return res.data;
  },
};
