import React, { useEffect, useState, useCallback, useRef } from 'react';
import * as ImagePicker from 'expo-image-picker';
import {
  View, Text, StyleSheet, ScrollView, TouchableOpacity,
  TextInput, Image, ActivityIndicator, Alert, Platform, Modal, RefreshControl, useWindowDimensions,
} from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { useRouter } from 'expo-router';
import { useLocalSearchParams } from 'expo-router';
import Head from 'expo-router/head';
import { useAuthStore } from '../../store/authStore';
import { useBookingStore } from '../../store/bookingStore';
import { api } from '../../utils/api';
import { showAlertWithButtons, showConfirm } from '../../utils/alert';
import PaymentReminderBanner from '../../components/PaymentReminderBanner';
import ProviderAlertBanner from '../../components/ProviderAlertBanner';
import EmailVerificationBanner from '../../components/EmailVerificationBanner';
import RewardsBanner from '../../components/RewardsBanner';
import ProviderOnboardingCard from '../../components/ProviderOnboardingCard';
import AddressAutocomplete from '../../components/AddressAutocomplete';
import { SiteFooter } from '../../components/SiteFooter';
import { HeroCarousel, HowItWorksSteps } from '../../components/HeroCarousel';

// ─── SKILL CATEGORIES (same as provider profile) ─────────────────────────────

// High-quality direct Unsplash photo URLs (the legacy source.unsplash.com
// proxy was deprecated by Unsplash in 2024 — it now returns 503, which is
// why the home grid showed blank grey cards). These IDs are publicly hosted
// images that 200 from the images.unsplash.com CDN.
const FALLBACK_COVERS: Record<string, string> = {
  assembly:          'https://images.unsplash.com/photo-1503602642458-232111445657?w=500&q=75&auto=format&fit=crop',
  cleaning:          'https://images.unsplash.com/photo-1581578731548-c64695cc6952?w=500&q=75&auto=format&fit=crop',
  home_improvements: 'https://images.unsplash.com/photo-1572021335469-31706a17aaef?w=500&q=75&auto=format&fit=crop',
  moving:            'https://images.unsplash.com/photo-1600585154340-be6161a56a0c?w=500&q=75&auto=format&fit=crop',
  outdoor:           'https://images.unsplash.com/photo-1416879595882-3373a0480b5b?w=500&q=75&auto=format&fit=crop',
  personal:          'https://images.unsplash.com/photo-1521791136064-7986c2920216?w=500&q=75&auto=format&fit=crop',
  it_tech:           'https://images.unsplash.com/photo-1518770660439-4636190af475?w=500&q=75&auto=format&fit=crop',
  events:            'https://images.unsplash.com/photo-1530103862676-de8c9debad1d?w=500&q=75&auto=format&fit=crop',
  other:             'https://images.unsplash.com/photo-1581092334651-ddf26d9a09d0?w=500&q=75&auto=format&fit=crop',
};

// Keyword-based cover fallback for admin-created categories that have no
// uploaded image and no id in FALLBACK_COVERS (e.g. "CCTV install").
const LOCAL_COVERS: Record<string, any> = {
  assembly: require('../../assets/images/categories/assembly.jpg'),
  cleaning: require('../../assets/images/categories/cleaning.jpg'),
  home_improvements: require('../../assets/images/categories/home_improvements.jpg'),
  moving: require('../../assets/images/categories/moving.jpg'),
  outdoor: require('../../assets/images/categories/outdoor.jpg'),
  personal: require('../../assets/images/categories/personal.jpg'),
  it_tech: require('../../assets/images/categories/it_tech.jpg'),
  events:            require('../../assets/images/categories/events.jpg'),
  security_access:   require('../../assets/images/categories/security_access.jpg'),
  networking:        require('../../assets/images/categories/networking.jpg'),
  smart_home:        require('../../assets/images/categories/smart_home.jpg'),
  other:             require('../../assets/images/categories/other.jpg'),
};

const KEYWORD_COVERS: { kw: string[]; url: string }[] = [
  { kw: ['cctv', 'surveillance', 'security camera', 'camera install', 'security system', 'alarm', 'video doorbell'], url: 'https://images.unsplash.com/photo-1549109926-58f039549485?w=500&q=75&auto=format&fit=crop' },
];
const coverByKeyword = (name?: string): string | undefined => {
  if (!name) return undefined;
  const n = name.toLowerCase();
  for (const e of KEYWORD_COVERS) if (e.kw.some(k => n.includes(k))) return e.url;
  return undefined;
};

const SKILL_CATEGORIES = [
  {
    id: 'assembly', name: 'Furniture Assembly', icon: 'cube-outline' as const,
    color: '#2563eb', bg: '#eff6ff',
    skills: ['IKEA furniture assembly', 'Office furniture assembly', 'Bed assembly', 'Wardrobe assembly', 'Shelf mounting', 'TV mounting'],
  },
  {
    id: 'cleaning', name: 'Cleaning', icon: 'sparkles-outline' as const,
    color: '#0891b2', bg: '#ecfeff',
    skills: ['House cleaning', 'Deep cleaning', 'Office cleaning', 'Move-out cleaning', 'Window washing', 'Carpet cleaning'],
  },
  {
    id: 'home_improvements', name: 'Home Improvements', icon: 'hammer-outline' as const,
    color: '#7c3aed', bg: '#f5f3ff',
    skills: ['Appliance installation', 'Door & furniture repair', 'Painting', 'Tiling', 'Flooring', 'Drywall', 'Plumbing', 'Electrical'],
  },
  {
    id: 'moving', name: 'Moving & Delivery', icon: 'car-outline' as const,
    color: '#d97706', bg: '#fffbeb',
    skills: ['Moving help', 'Packing', 'Furniture moving', 'Delivery', 'Junk removal'],
  },
  {
    id: 'outdoor', name: 'Outdoor Work', icon: 'leaf-outline' as const,
    color: '#16a34a', bg: '#f0fdf4',
    skills: ['Lawn care', 'Snow removal', 'Gardening', 'Pressure washing', 'Fence installation'],
  },
  {
    id: 'personal', name: 'Personal Assistance', icon: 'person-outline' as const,
    color: '#db2777', bg: '#fdf2f8',
    skills: ['Errands', 'Shopping assistant', 'Pet care', 'Senior care'],
  },
  {
    id: 'it_tech', name: 'IT & Tech', icon: 'laptop-outline' as const,
    color: '#0f766e', bg: '#f0fdfa',
    skills: ['Computer setup', 'Smart TV setup', 'Phone repair', 'Network setup', 'Data recovery'],
  },
  {
    id: 'events', name: 'Events & Parties', icon: 'balloon-outline' as const,
    color: '#9333ea', bg: '#faf5ff',
    skills: ['Event setup', 'Photography', 'Kitchen help', 'Bartending'],
  },
  {
    id: 'security_access', name: 'Security & Access Control', icon: 'shield-checkmark-outline' as const,
    color: '#1d4ed8', bg: '#eff6ff',
    skills: ['Smart Lock Installation', 'Access Control Systems', 'Burglar Alarm Systems', 'Video Doorbell Installation', 'Intercom Systems', 'Security System Troubleshooting'],
  },
  {
    id: 'networking', name: 'Networking & Wi-Fi', icon: 'wifi-outline' as const,
    color: '#0f766e', bg: '#f0fdfa',
    skills: ['Wi-Fi Access Point Installation', 'Ethernet & LAN Cabling', 'Network Equipment Installation', 'Network Troubleshooting', 'Wi-Fi Dead Zone Fix'],
  },
  {
    id: 'smart_home', name: 'Smart Home', icon: 'home-outline' as const,
    color: '#7c3aed', bg: '#f5f3ff',
    skills: ['Smart Home Installation', 'Smart Device Setup'],
  },
  {
    id: 'other', name: 'Other', icon: 'ellipsis-horizontal-outline' as const,
    color: '#6b7280', bg: '#f9fafb',
    skills: ['Handyman', 'Tutoring', 'Translation', 'Driver'],
  },
];

// ─── BOOKING FLOW STEPS ───────────────────────────────────────────────────────
type BookingStep = 'home' | 'skills' | 'details' | 'address' | 'datetime' | 'taskers' | 'tasker_profile' | 'confirm' | 'success' | 'out_of_area' | 'photo_result';

interface BookingState {
  categoryId: string;
  categoryName: string;
  skillName: string;
  taskDescription: string;
  address: string;
  city: string;
  state: string;
  unit: string;
  zip: string;
  dates: string[];      // multiple selected dates
  date: string;         // primary date (first selected)
  timeFrom: string;     // start time
  timeTo: string;       // end time
  time: string;         // primary time (timeFrom)
  selectedTasker: any | null;
  photos: string[]; // base64 photos from client
  lat?: number;       // client latitude (for executor location filter)
  lng?: number;       // client longitude
}

const TIMES = ['08:00', '09:00', '10:00', '11:00', '12:00', '13:00', '14:00', '15:00', '16:00', '17:00', '18:00', '19:00', '20:00'];

// Convert a 24h "HH:MM" value to a US 12h AM/PM label (display only — the
// stored value stays "HH:MM" so time comparisons/sorting keep working).
const to12h = (t?: string) => {
  if (!t) return '';
  const [hStr, m] = t.split(':');
  let h = parseInt(hStr, 10);
  if (isNaN(h)) return t;
  const ampm = h >= 12 ? 'PM' : 'AM';
  h = h % 12;
  if (h === 0) h = 12;
  return `${h}:${m} ${ampm}`;
};

// Short weekday labels indexed by JS getDay() (0=Sun … 6=Sat).
const WEEKDAY_LABELS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];

// Convert an executor's availability_slots (day_of_week is Monday-indexed:
// 0=Mon … 6=Sun) into JS getDay() day numbers (0=Sun … 6=Sat) so they line up
// with the booking calendar's date strip.
const getProviderAvailableDays = (slots?: any[]): number[] => {
  if (!Array.isArray(slots)) return [];
  const set = new Set<number>();
  for (const s of slots) {
    if (s && s.is_active && typeof s.day_of_week === 'number') {
      set.add((s.day_of_week + 1) % 7);
    }
  }
  return Array.from(set).sort((a, b) => a - b);
};

// Availability for the next 7 calendar days. Uses specific-date slots first
// (current model), with day_of_week as a fallback for any legacy recurring slots.
const getNext7Availability = (slots?: any[]) => {
  const activeDates = new Set<string>();
  const activeDows = new Set<number>();
  if (Array.isArray(slots)) {
    for (const s of slots) {
      if (!s || !s.is_active) continue;
      if (s.specific_date) activeDates.add(String(s.specific_date));
      else if (typeof s.day_of_week === 'number') activeDows.add((s.day_of_week + 1) % 7);
    }
  }
  const wk = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
  const out: { iso: string; dow: string; num: number; available: boolean }[] = [];
  for (let i = 0; i < 7; i++) {
    const d = new Date();
    d.setDate(d.getDate() + i);
    const iso = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
    out.push({ iso, dow: wk[d.getDay()], num: d.getDate(), available: activeDates.has(iso) || activeDows.has(d.getDay()) });
  }
  return out;
};

const STATE_CITIES: Record<string, string[]> = {
  Alabama: ['Birmingham', 'Montgomery', 'Huntsville', 'Mobile', 'Tuscaloosa'],
  Alaska: ['Anchorage', 'Fairbanks', 'Juneau', 'Wasilla', 'Sitka'],
  Arizona: ['Phoenix', 'Tucson', 'Mesa', 'Chandler', 'Scottsdale'],
  Arkansas: ['Little Rock', 'Fayetteville', 'Fort Smith', 'Springdale', 'Jonesboro'],
  California: ['Los Angeles', 'San Diego', 'San Jose', 'San Francisco', 'Sacramento'],
  Colorado: ['Denver', 'Colorado Springs', 'Aurora', 'Fort Collins', 'Boulder'],
  Connecticut: ['Bridgeport', 'New Haven', 'Stamford', 'Hartford', 'Waterbury'],
  Delaware: ['Wilmington', 'Dover', 'Newark', 'Middletown', 'Smyrna'],
  Florida: ['Miami', 'Orlando', 'Tampa', 'Jacksonville', 'Fort Lauderdale'],
  Georgia: ['Atlanta', 'Savannah', 'Augusta', 'Columbus', 'Macon'],
  Hawaii: ['Honolulu', 'Hilo', 'Kailua', 'Kapolei', 'Kahului'],
  Idaho: ['Boise', 'Meridian', 'Nampa', 'Idaho Falls', 'Pocatello'],
  Illinois: ['Chicago', 'Niles', 'Skokie', 'Evanston', 'Des Plaines', 'Schaumburg', 'Naperville', 'Aurora', 'Joliet', 'Rockford'],
  Indiana: ['Indianapolis', 'Fort Wayne', 'Evansville', 'South Bend', 'Carmel'],
  Iowa: ['Des Moines', 'Cedar Rapids', 'Davenport', 'Sioux City', 'Iowa City'],
  Kansas: ['Wichita', 'Overland Park', 'Kansas City', 'Olathe', 'Topeka'],
  Kentucky: ['Louisville', 'Lexington', 'Bowling Green', 'Owensboro', 'Covington'],
  Louisiana: ['New Orleans', 'Baton Rouge', 'Shreveport', 'Lafayette', 'Lake Charles'],
  Maine: ['Portland', 'Lewiston', 'Bangor', 'South Portland', 'Auburn'],
  Maryland: ['Baltimore', 'Columbia', 'Germantown', 'Silver Spring', 'Frederick'],
  Massachusetts: ['Boston', 'Worcester', 'Springfield', 'Cambridge', 'Lowell'],
  Michigan: ['Detroit', 'Grand Rapids', 'Warren', 'Ann Arbor', 'Lansing'],
  Minnesota: ['Minneapolis', 'Saint Paul', 'Rochester', 'Duluth', 'Bloomington'],
  Mississippi: ['Jackson', 'Gulfport', 'Southaven', 'Hattiesburg', 'Biloxi'],
  Missouri: ['Kansas City', 'St. Louis', 'Springfield', 'Columbia', 'Independence'],
  Montana: ['Billings', 'Missoula', 'Great Falls', 'Bozeman', 'Helena'],
  Nebraska: ['Omaha', 'Lincoln', 'Bellevue', 'Grand Island', 'Kearney'],
  Nevada: ['Las Vegas', 'Henderson', 'Reno', 'North Las Vegas', 'Sparks'],
  'New Hampshire': ['Manchester', 'Nashua', 'Concord', 'Dover', 'Rochester'],
  'New Jersey': ['Newark', 'Jersey City', 'Paterson', 'Edison', 'Trenton'],
  'New Mexico': ['Albuquerque', 'Las Cruces', 'Rio Rancho', 'Santa Fe', 'Roswell'],
  'New York': ['New York', 'Buffalo', 'Rochester', 'Yonkers', 'Syracuse'],
  'North Carolina': ['Charlotte', 'Raleigh', 'Greensboro', 'Durham', 'Winston-Salem'],
  'North Dakota': ['Fargo', 'Bismarck', 'Grand Forks', 'Minot', 'West Fargo'],
  Ohio: ['Columbus', 'Cleveland', 'Cincinnati', 'Toledo', 'Akron'],
  Oklahoma: ['Oklahoma City', 'Tulsa', 'Norman', 'Broken Arrow', 'Edmond'],
  Oregon: ['Portland', 'Salem', 'Eugene', 'Gresham', 'Bend'],
  Pennsylvania: ['Philadelphia', 'Pittsburgh', 'Allentown', 'Erie', 'Reading'],
  'Rhode Island': ['Providence', 'Warwick', 'Cranston', 'Pawtucket', 'Newport'],
  'South Carolina': ['Charleston', 'Columbia', 'Greenville', 'Myrtle Beach', 'Rock Hill'],
  'South Dakota': ['Sioux Falls', 'Rapid City', 'Aberdeen', 'Brookings', 'Watertown'],
  Tennessee: ['Nashville', 'Memphis', 'Knoxville', 'Chattanooga', 'Clarksville'],
  Texas: ['Houston', 'Dallas', 'San Antonio', 'Austin', 'Fort Worth'],
  Utah: ['Salt Lake City', 'West Valley City', 'Provo', 'West Jordan', 'Orem'],
  Vermont: ['Burlington', 'South Burlington', 'Rutland', 'Barre', 'Montpelier'],
  Virginia: ['Virginia Beach', 'Richmond', 'Norfolk', 'Arlington', 'Alexandria'],
  Washington: ['Seattle', 'Spokane', 'Tacoma', 'Bellevue', 'Vancouver'],
  'West Virginia': ['Charleston', 'Huntington', 'Morgantown', 'Parkersburg', 'Wheeling'],
  Wisconsin: ['Milwaukee', 'Madison', 'Green Bay', 'Kenosha', 'Racine'],
  Wyoming: ['Cheyenne', 'Casper', 'Laramie', 'Gillette', 'Rock Springs'],
};

const US_STATES = ['Alabama','Alaska','Arizona','Arkansas','California','Colorado','Connecticut','Delaware','Florida','Georgia','Hawaii','Idaho','Illinois','Indiana','Iowa','Kansas','Kentucky','Louisiana','Maine','Maryland','Massachusetts','Michigan','Minnesota','Mississippi','Missouri','Montana','Nebraska','Nevada','New Hampshire','New Jersey','New Mexico','New York','North Carolina','North Dakota','Ohio','Oklahoma','Oregon','Pennsylvania','Rhode Island','South Carolina','South Dakota','Tennessee','Texas','Utah','Vermont','Virginia','Washington','West Virginia','Wisconsin','Wyoming'];


function getDates() {
  const dates: { label: string; dayName: string; dayNum: number; value: string }[] = [];
  const days = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
  const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  for (let i = 0; i < 14; i++) {
    const d = new Date();
    d.setDate(d.getDate() + i);
    dates.push({
      label: `${months[d.getMonth()]} ${d.getDate()}`,
      dayName: days[d.getDay()],
      dayNum: d.getDate(),
      value: `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`,
    });
  }
  return dates;
}

// ─── PROVIDER DASHBOARD ─────────────────────────────────────────────────────
const STATUS_LABELS: Record<string, { label: string; color: string; bg: string }> = {
  posted:                    { label: 'New',              color: '#2563eb', bg: '#eff6ff' },
  offering:                  { label: 'Offers',           color: '#7c3aed', bg: '#f5f3ff' },
  assigned:                  { label: 'Assigned',         color: '#d97706', bg: '#fffbeb' },
  hold_placed:               { label: 'Payment confirmed',color: '#059669', bg: '#ecfdf5' },
  on_the_way:                { label: 'On the way',       color: '#0891b2', bg: '#ecfeff' },
  started:                   { label: 'In progress',      color: '#ea580c', bg: '#fff7ed' },
  completed_pending_payment: { label: 'Awaiting payment', color: '#ca8a04', bg: '#fefce8' },
  paid:                      { label: 'Paid',             color: '#16a34a', bg: '#f0fdf4' },
  cancelled:                 { label: 'Cancelled',        color: '#dc2626', bg: '#fef2f2' },
};

function ProviderDashboard() {
  const { user } = useAuthStore();
  const router = useRouter();
  const [tasks, setTasks] = useState<any[]>([]);
  const [myTasks, setMyTasks] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [activeTab, setActiveTab] = useState<'available' | 'my'>('available');
  const [statFilter, setStatFilter] = useState<'available' | 'my' | 'done' | null>(null);
  // Sub-filter for 'My tasks' tab — group by stage
  const [myFilter, setMyFilter] = useState<'all' | 'pending' | 'assigned' | 'in_progress' | 'pending_pay' | 'paid'>('all');

  const load = async () => {
    try {
      const [avail, mine] = await Promise.all([api.getAvailableTasks(), api.getTasks()]);
      setTasks(Array.isArray(avail) ? avail : []);
      setMyTasks(Array.isArray(mine) ? mine : []);
    } catch {}
    setLoading(false);
    setRefreshing(false);
  };

  useEffect(() => { load(); }, []);

  const matchesMyFilter = (task: any): boolean => {
    if (myFilter === 'all') return true;
    if (myFilter === 'pending') return task.status === 'pending_acceptance';
    if (myFilter === 'assigned') return task.status === 'assigned' || task.status === 'accepted';
    if (myFilter === 'in_progress') return ['on_the_way', 'started', 'in_progress'].includes(task.status);
    if (myFilter === 'pending_pay') return task.status === 'completed_pending_payment';
    if (myFilter === 'paid') return task.status === 'paid' || task.status === 'completed';
    return true;
  };
  const myFiltered = myTasks.filter(matchesMyFilter);
  const displayed = activeTab === 'available' ? tasks : myFiltered;

  return (
    <View style={{ flex: 1, backgroundColor: '#fff' }}>
      {/* Header */}
      <View style={{ paddingTop: 56, paddingHorizontal: 20, paddingBottom: 12, backgroundColor: '#fff' }}>
        <Text style={{ fontSize: 26, fontWeight: '800', color: '#111827' }}>
          Hi, {user?.name?.split(' ')[0] || 'Pro'} 👋
        </Text>
        <Text style={{ fontSize: 14, color: '#6b7280', marginTop: 2 }}>Your tasks for today</Text>
      </View>

      <PaymentReminderBanner />
      <ProviderAlertBanner />

      <ProviderOnboardingCard />

      {/* Stats row — clickable tiles */}
      <View style={{ flexDirection: 'row', gap: 10, paddingHorizontal: 16, marginBottom: 12 }}>
        {[
          { label: 'New', count: tasks.length, color: '#2563eb', bg: '#eff6ff', tab: 'available' },
          { label: 'Mine', count: myTasks.filter(t => !['paid','completed_pending_payment','completed'].includes(t.status)).length, color: '#059669', bg: '#ecfdf5', tab: 'my' },
          { label: 'Done', count: myTasks.filter(t => ['paid','completed_pending_payment','completed'].includes(t.status)).length, color: '#7c3aed', bg: '#f5f3ff', tab: 'done' },
        ].map(stat => {
          const isActive = statFilter === stat.tab;
          return (
            <TouchableOpacity
              key={stat.label}
              style={[
                { flex: 1, backgroundColor: stat.bg, borderRadius: 14, padding: 14, alignItems: 'center' },
                isActive && { borderWidth: 2, borderColor: stat.color },
              ]}
              onPress={() => {
                setStatFilter(stat.tab as any);
                router.push({ pathname: '/(tabs)/tasks', params: { tab: stat.tab } });
              }}
            >
              <Text style={{ fontSize: 26, fontWeight: '800', color: stat.color }}>{stat.count}</Text>
              <Text style={{ fontSize: 12, color: stat.color, fontWeight: '600', marginTop: 2 }}>{stat.label}</Text>
            </TouchableOpacity>
          );
        })}
      </View>

      {/* Tabs */}
      <View style={{ flexDirection: 'row', marginHorizontal: 16, backgroundColor: '#f3f4f6', borderRadius: 12, padding: 4, marginBottom: 12 }}>
        {(['available', 'my'] as const).map(tab => (
          <TouchableOpacity key={tab} style={[{ flex: 1, paddingVertical: 10, borderRadius: 10, alignItems: 'center' }, activeTab === tab && { backgroundColor: '#fff', shadowColor: '#000', shadowOpacity: 0.08, shadowRadius: 4, elevation: 2 }]}
            onPress={() => setActiveTab(tab)}>
            <Text style={{ fontSize: 14, fontWeight: '700', color: activeTab === tab ? '#111827' : '#6b7280' }}>
              {tab === 'available' ? '🔍 Available' : '📋 My tasks'}
            </Text>
          </TouchableOpacity>
        ))}
      </View>

      {/* Sub-filter chips — visible only on "My tasks" tab */}
      {activeTab === 'my' && (
        <View style={{ maxHeight: 44, marginBottom: 10 }}>
        <ScrollView
          horizontal
          showsHorizontalScrollIndicator={false}
          contentContainerStyle={{ paddingHorizontal: 16, gap: 8, alignItems: 'center' }}
        >
          {([
            { id: 'all', label: 'All', icon: 'layers-outline', color: '#374151' },
            { id: 'pending', label: 'Awaiting', icon: 'hourglass-outline', color: '#7c3aed' },
            { id: 'assigned', label: 'Assigned', icon: 'briefcase-outline', color: '#f59e0b' },
            { id: 'in_progress', label: 'In progress', icon: 'time-outline', color: '#2563eb' },
            { id: 'pending_pay', label: 'Awaiting payment', icon: 'card-outline', color: '#dc2626' },
            { id: 'paid', label: 'Paid', icon: 'checkmark-circle-outline', color: '#059669' },
          ] as { id: typeof myFilter; label: string; icon: any; color: string }[]).map(chip => {
            const count = chip.id === 'all'
              ? myTasks.length
              : myTasks.filter(t => {
                  if (chip.id === 'pending') return t.status === 'pending_acceptance';
                  if (chip.id === 'assigned') return ['assigned','accepted'].includes(t.status);
                  if (chip.id === 'in_progress') return ['on_the_way','started','in_progress'].includes(t.status);
                  if (chip.id === 'pending_pay') return t.status === 'completed_pending_payment';
                  if (chip.id === 'paid') return ['paid','completed'].includes(t.status);
                  return false;
                }).length;
            const active = myFilter === chip.id;
            return (
              <TouchableOpacity
                key={chip.id}
                style={[
                  { flexDirection: 'row', alignItems: 'center', gap: 6, paddingHorizontal: 12, height: 34,
                    borderRadius: 17, backgroundColor: active ? chip.color : '#fff', alignSelf: 'center',
                    borderWidth: 1, borderColor: active ? chip.color : '#e5e7eb' },
                ]}
                onPress={() => setMyFilter(chip.id)}
                data-testid={`provider-filter-${chip.id}`}
              >
                <Ionicons name={chip.icon} size={14} color={active ? '#fff' : chip.color} />
                <Text style={{ fontSize: 12, fontWeight: '700', color: active ? '#fff' : chip.color }}>
                  {chip.label} ({count})
                </Text>
              </TouchableOpacity>
            );
          })}
        </ScrollView>
        </View>
      )}

      {/* Task list */}
      {loading ? (
        <View style={{ flex: 1, justifyContent: 'center', alignItems: 'center' }}>
          <ActivityIndicator size="large" color="#2563eb" />
        </View>
      ) : (
        <ScrollView
          style={{ flex: 1 }}
          contentContainerStyle={{ paddingHorizontal: 16, paddingBottom: 32 }}
          refreshControl={<RefreshControl refreshing={refreshing} onRefresh={() => { setRefreshing(true); load(); }} />}
        >
          {displayed.length === 0 ? (
            <View style={{ alignItems: 'center', paddingTop: 60, gap: 12 }}>
              <Ionicons name="clipboard-outline" size={56} color="#d1d5db" />
              <Text style={{ fontSize: 18, fontWeight: '700', color: '#9ca3af' }}>No tasks</Text>
              <Text style={{ fontSize: 14, color: '#9ca3af', textAlign: 'center' }}>
                {activeTab === 'available'
                  ? 'No new tasks in your area yet'
                  : myFilter !== 'all'
                  ? 'No tasks in this category. Try another filter.'
                  : 'You haven\'t accepted any tasks yet'}
              </Text>
            </View>
          ) : displayed.map(task => {
            const st = STATUS_LABELS[task.status] || { label: task.status, color: '#6b7280', bg: '#f3f4f6' };
            return (
              <TouchableOpacity key={task.task_id} style={{ backgroundColor: '#fff', borderRadius: 16, padding: 16, marginBottom: 12, borderWidth: 1, borderColor: '#e5e7eb', shadowColor: '#000', shadowOpacity: 0.04, shadowRadius: 8, elevation: 2 }}
                onPress={() => router.push({ pathname: '/task-detail', params: { id: task.task_id } })}>
                <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: 8 }}>
                  <Text style={{ fontSize: 16, fontWeight: '700', color: '#111827', flex: 1, marginRight: 8 }} numberOfLines={2}>{task.title}</Text>
                  <View style={{ backgroundColor: st.bg, borderRadius: 20, paddingHorizontal: 10, paddingVertical: 4 }}>
                    <Text style={{ fontSize: 11, fontWeight: '700', color: st.color }}>{st.label}</Text>
                  </View>
                </View>
                {task.description ? <Text style={{ fontSize: 13, color: '#6b7280', marginBottom: 8 }} numberOfLines={2}>{task.description}</Text> : null}
                <View style={{ flexDirection: 'row', gap: 16 }}>
                  {task.address ? <View style={{ flexDirection: 'row', alignItems: 'center', gap: 4 }}><Ionicons name="location-outline" size={13} color="#9ca3af" /><Text style={{ fontSize: 12, color: '#9ca3af' }}>{task.address}</Text></View> : null}
                  {task.scheduled_date ? <View style={{ flexDirection: 'row', alignItems: 'center', gap: 4 }}><Ionicons name="calendar-outline" size={13} color="#9ca3af" /><Text style={{ fontSize: 12, color: '#9ca3af' }}>{task.scheduled_date}</Text></View> : null}
                  {task.estimated_price ? <View style={{ flexDirection: 'row', alignItems: 'center', gap: 4 }}><Ionicons name="cash-outline" size={13} color="#9ca3af" /><Text style={{ fontSize: 12, color: '#9ca3af' }}>${task.estimated_price}/hr</Text></View> : null}
                </View>
              </TouchableOpacity>
            );
          })}
        </ScrollView>
      )}
    </View>
  );
}

export default function HomeScreen() {
  const router = useRouter();
  const { user } = useAuthStore();
  // ALL HOOKS MUST BE CALLED BEFORE ANY CONDITIONAL RETURN (Rules of Hooks)
  const { addBooking } = useBookingStore();
  const { width: winW } = useWindowDimensions();
  const [step, setStep] = useState<BookingStep>('home');
  const [showFullHome, setShowFullHome] = useState(false);
  const [paymentBlocked, setPaymentBlocked] = useState(false);
  useEffect(() => {
    if (user?.role !== 'client') { setPaymentBlocked(false); return; }
    api.getPaymentReminders().then((r: any) => setPaymentBlocked(!!r?.blocked)).catch(() => {});
  }, [user?.user_id, user?.role]);
  const [forcedProvider, setForcedProvider] = useState<any | null>(null);
  const [providerAvailableDays, setProviderAvailableDays] = useState<number[]>([]);
  const [providerDates, setProviderDates] = useState<string[]>([]);
  const [providerCats, setProviderCats] = useState<string[]>([]);
  const [providerSchedule, setProviderSchedule] = useState<any | null>(null);
  useEffect(() => {
    setProviderSchedule(null);
    if (!forcedProvider?.user_id) return;
    let alive = true;
    api.getExecutorSchedule(forcedProvider.user_id).then(r => { if (alive) setProviderSchedule(r); }).catch(() => {});
    return () => { alive = false; };
  }, [forcedProvider?.user_id]);
  const [stateModalVisible, setStateModalVisible] = useState(false);
  const bookParams = useLocalSearchParams();
  const [booking, setBooking] = useState<BookingState>({
    categoryId: '', categoryName: '', skillName: '', taskDescription: '',
    address: '', city: '', state: 'Illinois', unit: '', zip: '', dates: [], date: '', timeFrom: '', timeTo: '', time: '', selectedTasker: null,
    photos: [],
  });
  const [taskers, setTaskers] = useState<any[]>([]);
  const [loadingTaskers, setLoadingTaskers] = useState(false);
  const [otherDatesTaskers, setOtherDatesTaskers] = useState<any[]>([]);
  const [showingOtherDates, setShowingOtherDates] = useState(false);
  const [waitlistJoined, setWaitlistJoined] = useState(false);
  const [expandedTaskerSkill, setExpandedTaskerSkill] = useState<number | null>(null);
  const waitlistRecordedRef = React.useRef<string>('');
  const [booking_submitting, setBookingSubmitting] = useState(false);
  const [analyzingPhoto, setAnalyzingPhoto] = useState(false);
  const [photoResult, setPhotoResult] = useState<any>(null);
  const [scanPhotos, setScanPhotos] = useState<string[]>([]);
  const [selectedCandidate, setSelectedCandidate] = useState(0);
  const [showCatPicker, setShowCatPicker] = useState(false);
  const [installPrompt, setInstallPrompt] = useState<any>(null);
  const [canInstall, setCanInstall] = useState(false);
  const [isStandalone, setIsStandalone] = useState(false);
  const [installWaiting, setInstallWaiting] = useState(false);
  const submittingRef = useRef(false); // synchronous guard against rapid double-taps
  const [searchQuery, setSearchQuery] = useState('');
  const searchInputRef = useRef<TextInput>(null);
  const [addressSuggestions, setAddressSuggestions] = useState<any[]>([]);
  const [loadingGeo, setLoadingGeo] = useState(false);
  const [savedAddresses, setSavedAddresses] = useState<any[]>([]);
  const [serviceArea, setServiceArea] = useState<any>(null);
  const [checkingArea, setCheckingArea] = useState(false);

  // Load the configured working zone (public) for client-side pre-checks.
  useEffect(() => {
    (async () => {
      try { setServiceArea(await api.getServiceArea()); } catch {}
    })();
  }, []);

  const isInServiceArea = (state?: string, city?: string, lat?: number, lng?: number) => {
    const sa = serviceArea;
    if (!sa || !sa.enabled) return true;
    const states = (sa.states || []).map((x: string) => x.trim().toLowerCase());
    const cities = (sa.cities || []).map((x: string) => x.trim().toLowerCase());
    const centers = sa.centers || [];
    if (!states.length && !cities.length && !centers.length) return true;
    if (state && states.length && states.includes(String(state).trim().toLowerCase())) return true;
    if (city && cities.length && cities.includes(String(city).trim().toLowerCase())) return true;
    if (lat != null && lng != null && centers.length) {
      const toRad = (d: number) => (d * Math.PI) / 180;
      for (const c of centers) {
        const dLat = toRad(c.lat - lat), dLng = toRad(c.lng - lng);
        const a = Math.sin(dLat / 2) ** 2 + Math.cos(toRad(lat)) * Math.cos(toRad(c.lat)) * Math.sin(dLng / 2) ** 2;
        const miles = 3958.8 * 2 * Math.asin(Math.sqrt(a));
        if (miles <= (c.radius_miles || 30)) return true;
      }
    }
    return false;
  };

  // Geocode (if needed) + service-area check. On failure, saves the person to
  // the waitlist and switches to the out_of_area screen. Returns true if allowed.
  const ensureInServiceArea = async (): Promise<boolean> => {
    if (!serviceArea?.enabled) return true;
    let gLat = booking.lat;
    let gLng = booking.lng;
    if (gLat == null || gLng == null) {
      const q = [booking.address, booking.city, booking.state, booking.zip].filter(Boolean).join(', ');
      if (q) {
        try {
          const r = await fetch(
            `https://nominatim.openstreetmap.org/search?format=json&q=${encodeURIComponent(q)}&countrycodes=us&limit=1&accept-language=en`,
            { headers: { 'User-Agent': 'Ono-Fix/1.0' } }
          );
          const d = await r.json();
          if (d && d[0]) {
            gLat = parseFloat(d[0].lat);
            gLng = parseFloat(d[0].lon);
            setBooking(b => ({ ...b, lat: gLat!, lng: gLng! }));
          }
        } catch { /* ignore geocoding errors */ }
      }
    }
    if (isInServiceArea(booking.state, booking.city, gLat, gLng)) return true;
    api.addToWaitlist({
      email: user?.email,
      name: user?.name || user?.full_name,
      phone: user?.phone,
      state: booking.state,
      city: booking.city,
      zip: booking.zip,
      address: booking.address,
      latitude: gLat,
      longitude: gLng,
      category: booking.categoryId,
      category_name: booking.categoryName,
      source: 'booking',
    }).catch(() => {});
    setStep('out_of_area');
    return false;
  };

  // Prefill the booking address from the client's saved (default) address.
  useEffect(() => {
    if (!user) return;
    let cancelled = false;
    (async () => {
      try {
        const res = await api.getSavedAddresses();
        const list = res?.addresses || res || [];
        if (cancelled || !Array.isArray(list)) return;
        setSavedAddresses(list);
        if (list.length > 0) {
          const a = list.find((x: any) => x.is_default) || list[0];
          setBooking(b => (b.address ? b : {
            ...b,
            address: a.street || a.address || '',
            city: a.city || '',
            state: a.state || b.state,
            unit: a.unit || '',
            zip: a.zip || '',
          }));
        }
      } catch {}
    })();
    return () => { cancelled = true; };
  }, [user]);

  // When a skill search returns no pros at all in the client's area, quietly log
  // the unmet demand (so admins can track where to recruit) and reassure the client.
  useEffect(() => {
    if (step !== 'taskers' || loadingTaskers) return;
    if (taskers.length !== 0 || otherDatesTaskers.length !== 0) return;
    const key = `${booking.categoryId}|${booking.city}`.toLowerCase();
    if (!booking.city || waitlistRecordedRef.current === key) return;
    waitlistRecordedRef.current = key;
    api.addToWaitlist({
      email: user?.email,
      name: user?.name || user?.full_name,
      phone: user?.phone,
      state: booking.state,
      city: booking.city,
      zip: booking.zip,
      address: booking.address,
      latitude: booking.lat,
      longitude: booking.lng,
      category: booking.categoryId,
      category_name: booking.categoryName || booking.skillName,
      source: 'no_pros',
    }).then(() => setWaitlistJoined(true)).catch(() => {});
  }, [step, loadingTaskers, taskers.length, otherDatesTaskers.length]);

  // "Book this pro" entry — launched from an executor profile with params.
  useEffect(() => {
    const pid = bookParams?.bookProvider as string | undefined;
    if (pid && (!forcedProvider || forcedProvider.user_id !== pid)) {
      const rate = bookParams?.providerRate ? parseFloat(bookParams.providerRate as string) : undefined;
      const minH = bookParams?.providerMinHours ? parseFloat(bookParams.providerMinHours as string) : 1;
      const prov = {
        user_id: pid,
        name: (bookParams?.providerName as string) || 'Pro',
        full_name: (bookParams?.providerName as string) || 'Pro',
        picture: (bookParams?.providerPicture as string) || null,
        final_hourly_rate: rate,
        hourly_rate: rate,
        minimum_hours: minH,
        profile: {},
      };
      setForcedProvider(prov);
      setBooking(b => ({ ...b, selectedTasker: prov }));
      const daysParam = bookParams?.providerDays as string | undefined;
      const days = daysParam ? daysParam.split(',').filter(x => x !== '').map(Number) : [];
      setProviderAvailableDays(days);
      const freeDates = String(bookParams?.providerDates || '').split(',').filter(Boolean);
      setProviderDates(freeDates);
      setProviderCats(String(bookParams?.providerCats || '').split(',').filter(Boolean));
      // Jump the date strip to the first available day (if constrained)
      const list = getDates();
      const idx = freeDates.length
        ? list.findIndex(d => freeDates.includes(d.value))
        : days.length ? list.findIndex(d => days.includes(new Date(d.value + 'T00:00:00').getDay())) : -1;
      if (idx >= 0) setCalDayIdx(idx);
      setStep('home');
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [bookParams?.bookProvider]);
  const [userCountry, setUserCountry] = useState<string>('US'); // default US
  const [ipCity, setIpCity] = useState<{ city: string; region: string } | null>(null);
  const [calDayIdx, setCalDayIdx] = useState(0); // for datetime step — must be here (Rules of Hooks)
  const [anyDayTime, setAnyDayTime] = useState(false); // "any day and time" checkbox
  const [unreadNotifs, setUnreadNotifs] = useState(0);
  React.useEffect(() => {
    if (!user) return;
    let alive = true;
    const fetch = async () => {
      try {
        const r = await api.getUnreadNotificationCount();
        if (alive) setUnreadNotifs(r?.unread_count || 0);
      } catch {}
    };
    fetch();
    const id = setInterval(fetch, 15000);
    return () => { alive = false; clearInterval(id); };
  }, [user]);
  const dates = getDates();

  // Resume an in-progress booking after the guest registered/logged in
  const [resumingBooking, setResumingBooking] = useState(false);
  React.useEffect(() => {
    if (!user) return;
    try {
      const raw = typeof window !== 'undefined' ? window.localStorage.getItem('pending_booking_draft') : null;
      if (!raw) return;
      const draft = JSON.parse(raw);
      if (draft && draft.selectedTasker) {
        setBooking(draft);
        setStep('confirm');
        setResumingBooking(true);
        window.localStorage.removeItem('pending_booking_draft');
      }
    } catch { /* ignore */ }
  }, [user?.user_id]);

  // After resume, auto-submit the booking so the registered user immediately
  // gets the order in their list — they don't need to click confirm twice.
  React.useEffect(() => {
    if (!resumingBooking) return;
    if (!user) return;
    if (!booking.selectedTasker) return;
    const t = setTimeout(() => {
      setResumingBooking(false);
      submitBooking();
    }, 800);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [resumingBooking, user?.user_id, booking.selectedTasker]);

  // Search results omit heavy portfolio photos; load them when the pro profile opens.
  const _profileTaskerId = step === 'tasker_profile' ? booking.selectedTasker?.user_id : null;
  React.useEffect(() => {
    if (!_profileTaskerId || booking.selectedTasker?.profile?.portfolio_photos) return;
    let alive = true;
    api.getExecutorProfile(_profileTaskerId).then((full: any) => {
      if (!alive || !full) return;
      const fullSkills: any[] = Array.isArray(full.skills) ? full.skills : [];
      const photosFor = (sk: any) => {
        const m = fullSkills.find((f: any) => f && typeof f === 'object' && (f.id || f.name) === (sk.id || sk.name));
        return m?.photos;
      };
      setBooking(b => {
        if (b.selectedTasker?.user_id !== _profileTaskerId) return b;
        const prof = b.selectedTasker.profile || {};
        const skills = Array.isArray(prof.skills)
          ? prof.skills.map((sk: any) => (sk && typeof sk === 'object' && photosFor(sk) ? { ...sk, photos: photosFor(sk) } : sk))
          : prof.skills;
        return { ...b, selectedTasker: { ...b.selectedTasker, profile: { ...prof, skills, portfolio_photos: full.portfolio_photos || [] } } };
      });
    }).catch(() => {});
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [_profileTaskerId]);


  // Detect the visitor's US city via IP so it can be offered first (only for US visitors)
  React.useEffect(() => {
    fetch('https://ipapi.co/json/')
      .then(r => r.json())
      .then(data => {
        setUserCountry(data.country_code || 'US');
        if (data.country_code === 'US' && data.city && data.region) setIpCity({ city: data.city, region: data.region });
      })
      .catch(() => {});
  }, []);

  // Load DB categories so admin-uploaded cover images and overrides show up
  // on the home grid. Falls back gracefully to the hardcoded SKILL_CATEGORIES
  // when the request fails or returns the enum-style list.
  const [dbCategories, setDbCategories] = useState<any[]>([]);
  React.useEffect(() => {
    api.getCategories()
      .then(async (data: any[]) => {
        if (!Array.isArray(data)) return;
        setDbCategories(data);
        // The list response omits the heavy base64 cover image (only a
        // `has_image` flag). Lazily fetch the actual image for DB categories
        // that have one so custom categories show their photo on the grid.
        const needImg = data.filter((c: any) => c.has_image && !c.image);
        if (needImg.length) {
          const fetched = await Promise.all(needImg.map(async (c: any) => {
            const id = c.category_id || c.id;
            try { const full = await api.getCategoryOne(id); return { id, image: full?.image }; }
            catch { return { id, image: null }; }
          }));
          setDbCategories(prev => prev.map((c: any) => {
            const hit = fetched.find(f => f.id === (c.category_id || c.id));
            return hit && hit.image ? { ...c, image: hit.image } : c;
          }));
        }
      })
      .catch(() => { /* keep defaults */ });
  }, []);

  // Build a map: category_id -> { image, name override, recommended_price }
  const dbCatById: Record<string, any> = React.useMemo(() => {
    const m: Record<string, any> = {};
    for (const c of dbCategories) {
      const key = c.category_id || c.id;
      if (key) m[key] = c;
    }
    return m;
  }, [dbCategories]);

  // Providers see their own tasks dashboard, not the client booking flow
  // (placed AFTER all hooks to comply with Rules of Hooks)
  if (user?.role === 'provider') {
    return <ProviderDashboard />;
  }

  // ── Helpers ──
  const goBack = () => {
    const prev: Record<BookingStep, BookingStep> = {
      home: 'home', skills: 'home', details: 'skills', address: 'details',
      datetime: 'address', taskers: 'datetime', tasker_profile: 'taskers', confirm: 'tasker_profile',
    };
    if (forcedProvider && step === 'confirm') { setStep('datetime'); return; }
    setStep(prev[step]);
  };

  const selectCategory = (cat: typeof SKILL_CATEGORIES[0]) => {
    if (paymentBlocked) {
      showConfirm(
        'New orders paused',
        'You have a completed service that hasn\u2019t been paid yet. Please pay for it first to book a new pro.',
        () => router.push('/(tabs)/bookings' as any),
        'Pay now',
        'Later',
      );
      return;
    }
    setBooking(b => ({ ...b, categoryId: cat.id, categoryName: cat.name, skillName: '' }));
    // Admin-created categories don't have predefined sub-skills — skip the
    // skills step and go straight to "describe your task".
    if (!cat.skills || cat.skills.length === 0) {
      setStep('details');
    } else {
      setStep('skills');
    }
  };

  const selectSkill = (skill: string) => {
    setBooking(b => ({ ...b, skillName: skill }));
    setStep('details');
  };

  useEffect(() => {
    if (step === 'photo_result' && photoResult && booking.city) {
      loadTaskers();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [photoResult, step]);

  const applyCandidate = (cand: any) => {
    const det = cand?.detection || {};
    setBooking(b => ({
      ...b,
      categoryId: det.category_id || b.categoryId,
      categoryName: det.category_name || b.categoryName,
      skillName: det.skill || b.skillName,
      taskDescription: det.summary || b.taskDescription,
    }));
  };

  // Client can correct a wrongly-detected category on the AI suggestion screen.
  const changeCategory = (catId: string, catName: string) => {
    setShowCatPicker(false);
    setPhotoResult((pr: any) => {
      if (!pr) return pr;
      const cands = [...(pr.candidates || [])];
      const c = { ...(cands[selectedCandidate] || {}) };
      c.detection = { ...(c.detection || {}), category_id: catId, category_name: catName };
      cands[selectedCandidate] = c;
      return { ...pr, candidates: cands };
    });
    // Category changed manually → search by category (clear the AI skill so we
    // don't accidentally filter to the wrong skill within the new category).
    setBooking(b => ({ ...b, categoryId: catId, categoryName: catName, skillName: '' }));
  };

  const runPhotoAnalysis = async (images: string[]) => {
    const imgs = (images || []).filter(Boolean).slice(0, 5);
    if (imgs.length === 0) return;
    setAnalyzingPhoto(true);
    setPhotoResult(null);
    setSelectedCandidate(0);
    setStep('photo_result');
    try {
      const data = await api.analyzeTaskPhoto({ images: imgs, city: booking.city || undefined });
      const cands = (data.candidates && data.candidates.length ? data.candidates : [{ detection: data.detection, estimate: data.estimate }]);
      setPhotoResult({ ...data, candidates: cands });
      setBooking(b => ({ ...b, photos: imgs.slice(0, 5) }));
      applyCandidate(cands[0]);
    } catch (e: any) {
      Alert.alert('Error', e?.response?.data?.detail || 'Could not analyze the photos. Please try again.');
      setStep('home');
    } finally {
      setAnalyzingPhoto(false);
    }
  };

  const chooseCandidate = (idx: number) => {
    setSelectedCandidate(idx);
    const cand = photoResult?.candidates?.[idx];
    if (cand) applyCandidate(cand);
  };

  const fileToCompressedBase64 = (file: File): Promise<string> =>
    new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onerror = () => reject(new Error('read failed'));
      reader.onload = () => {
        const img = new (window as any).Image();
        img.onload = () => {
          try {
            const maxDim = 1280;
            let w = img.width;
            let h = img.height;
            if (w > h && w > maxDim) { h = Math.round((h * maxDim) / w); w = maxDim; }
            else if (h >= w && h > maxDim) { w = Math.round((w * maxDim) / h); h = maxDim; }
            const canvas = document.createElement('canvas');
            canvas.width = w; canvas.height = h;
            const ctx = canvas.getContext('2d');
            if (!ctx) { reject(new Error('no ctx')); return; }
            ctx.drawImage(img, 0, 0, w, h);
            const dataUrl = canvas.toDataURL('image/jpeg', 0.7);
            resolve(dataUrl.includes(',') ? dataUrl.split(',')[1] : '');
          } catch (err) { reject(err as Error); }
        };
        img.onerror = () => reject(new Error('image decode failed'));
        img.src = reader.result as string;
      };
      reader.readAsDataURL(file);
    });

  const addScanPhotoWeb = (useCamera: boolean) => {
    const input = document.createElement('input');
    input.type = 'file';
    input.accept = 'image/*';
    if (useCamera) input.setAttribute('capture', 'environment');
    input.style.position = 'fixed';
    input.style.left = '-9999px';
    input.onchange = async (e: any) => {
      const file = e?.target?.files?.[0];
      try { if (input.parentNode) input.parentNode.removeChild(input); } catch {}
      if (!file) return;
      try {
        const b64 = await fileToCompressedBase64(file);
        if (b64) setScanPhotos(prev => [...prev, b64].slice(0, 5));
        else Alert.alert('Error', 'Could not read the image. Please try another photo.');
      } catch {
        Alert.alert('Error', 'Could not process the image. Please try another photo.');
      }
    };
    document.body.appendChild(input);
    input.click();
  };

  const addScanPhoto = async (useCamera = false) => {
    if (Platform.OS === 'web') { addScanPhotoWeb(useCamera); return; }
    try {
      if (useCamera) {
        const perm = await ImagePicker.requestCameraPermissionsAsync();
        if (!perm.granted) { Alert.alert('Error', 'Camera access is required'); return; }
        const r = await ImagePicker.launchCameraAsync({ mediaTypes: ImagePicker.MediaTypeOptions.Images, quality: 0.6, base64: true });
        if (!r.canceled && r.assets[0].base64) setScanPhotos(prev => [...prev, r.assets[0].base64!].slice(0, 5));
      } else {
        const perm = await ImagePicker.requestMediaLibraryPermissionsAsync();
        if (!perm.granted) { Alert.alert('Error', 'Gallery access is required'); return; }
        const r = await ImagePicker.launchImageLibraryAsync({ mediaTypes: ImagePicker.MediaTypeOptions.Images, quality: 0.6, base64: true });
        if (!r.canceled && r.assets[0].base64) setScanPhotos(prev => [...prev, r.assets[0].base64!].slice(0, 5));
      }
    } catch {
      Alert.alert('Error', 'Could not add the photo. Please try again.');
    }
  };

  const removeScanPhoto = (idx: number) => setScanPhotos(prev => prev.filter((_, i) => i !== idx));
  const analyzeScans = () => { if (scanPhotos.length) runPhotoAnalysis(scanPhotos); };

  // PWA home-screen shortcut: opening with ?scan=1 jumps straight to the camera.
  useEffect(() => {
    if (Platform.OS !== 'web' || typeof window === 'undefined') return;
    try {
      const p = new URLSearchParams(window.location.search);
      if (p.get('scan') === '1') setTimeout(() => addScanPhoto(true), 400);
    } catch {}
  }, []);

  // Capture the install prompt so we can offer an in-app "Install app" button.
  useEffect(() => {
    if (Platform.OS !== 'web' || typeof window === 'undefined') return;
    const standalone = (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches)
      || (window.navigator as any).standalone === true;
    if (standalone) { setIsStandalone(true); return; } // already installed
    const onPrompt = (e: any) => { e.preventDefault(); setInstallPrompt(e); setCanInstall(true); };
    window.addEventListener('beforeinstallprompt', onPrompt);
    // If the event already fired (captured globally in +html.tsx) before mount, use it.
    if ((window as any).__onoFixInstallPrompt) {
      setInstallPrompt((window as any).__onoFixInstallPrompt);
      setCanInstall(true);
    }
    const ua = window.navigator.userAgent || '';
    const isIOS = /iPad|iPhone|iPod/.test(ua) && !(window as any).MSStream;
    if (isIOS) setCanInstall(true); // iOS has no prompt event — we show instructions
    return () => window.removeEventListener('beforeinstallprompt', onPrompt);
  }, []);

  const installApp = async () => {
    const getPrompt = () => installPrompt || (typeof window !== 'undefined' ? (window as any).__onoFixInstallPrompt : null);
    let nativePrompt = getPrompt();
    // If Chrome hasn't dispatched beforeinstallprompt yet (fires a few seconds
    // after load), wait briefly for it before falling back to instructions.
    if (!nativePrompt && Platform.OS === 'web') {
      setInstallWaiting(true);
      for (let i = 0; i < 15 && !nativePrompt; i++) {
        await new Promise((r) => setTimeout(r, 200));
        nativePrompt = getPrompt();
      }
      setInstallWaiting(false);
    }
    if (nativePrompt) {
      try {
        nativePrompt.prompt();
        const choice = await nativePrompt.userChoice;
        if (choice && choice.outcome === 'accepted') setIsStandalone(true);
      } catch {}
      setInstallPrompt(null);
      setCanInstall(false);
      if (typeof window !== 'undefined') (window as any).__onoFixInstallPrompt = null;
      return;
    }
    // No native prompt available — show platform-specific instructions.
    let msg = 'Open the browser menu and choose "Install app" or "Add to Home Screen".';
    try {
      const ua = (typeof window !== 'undefined' && window.navigator.userAgent) || '';
      if (/iPad|iPhone|iPod/.test(ua)) {
        msg = 'In Safari: tap the Share button (□↑), then "Add to Home Screen". The Ono-Fix icon will open straight to the camera.';
      } else if (/Android/.test(ua)) {
        msg = 'This app may already be installed — check your home screen for the Ono-Fix icon and open it there.\n\nOtherwise, in Chrome tap the ⋮ menu (top-right), then "Install app" / "Add to Home screen".';
      } else {
        msg = 'In your browser: click the install icon in the address bar, or the ⋮ menu → "Install Ono-Fix".';
      }
    } catch {}
    showAlertWithButtons('Install Ono-Fix', msg, [{ text: 'Got it' }]);
  };

  const loadTaskers = async () => {
    setLoadingTaskers(true);
    try {
      const primaryDate = booking.dates.length > 0 ? booking.dates[0] : booking.date;

      // If we have a city but no coordinates, geocode the city first
      let clientLat = booking.lat;
      let clientLng = booking.lng;
      if (booking.city && (clientLat == null || clientLng == null)) {
        try {
          const geoRes = await fetch(
            `https://nominatim.openstreetmap.org/search?format=json&q=${encodeURIComponent(booking.city)}&limit=1&accept-language=en`,
            { headers: { 'User-Agent': 'Ono-Fix/1.0' } }
          );
          const geoData = await geoRes.json();
          if (geoData && geoData[0]) {
            clientLat = parseFloat(geoData[0].lat);
            clientLng = parseFloat(geoData[0].lon);
            // Save geocoded coords to booking state for reuse
            setBooking(b => ({ ...b, lat: clientLat!, lng: clientLng! }));
          }
        } catch { /* ignore geocoding errors */ }
      }

      const data = await api.getExecutorsBySkill({
        skill: booking.skillName,
        category: booking.categoryId,
        city: booking.city,
        lat: clientLat ?? undefined,
        lng: clientLng ?? undefined,
        date: primaryDate || undefined,
        timeFrom: booking.timeFrom || undefined,
      });
      const list = Array.isArray(data) ? data : [];
      setTaskers(list);
      setShowingOtherDates(false);
      setOtherDatesTaskers([]);

      // If nobody is free on the chosen date/time, check whether the same
      // region + skill has pros available on OTHER dates, so we can offer them.
      if (list.length === 0 && (primaryDate || booking.timeFrom)) {
        try {
          const alt = await api.getExecutorsBySkill({
            skill: booking.skillName,
            category: booking.categoryId,
            city: booking.city,
            lat: clientLat ?? undefined,
            lng: clientLng ?? undefined,
          });
          setOtherDatesTaskers(Array.isArray(alt) ? alt : []);
        } catch { /* ignore */ }
      }
    } catch {
      // On error show empty list (do NOT fallback to all executors — would show wrong city)
      setTaskers([]);
      setOtherDatesTaskers([]);
    } finally {
      setLoadingTaskers(false);
    }
  };

  const viewOtherDates = () => {
    setTaskers(otherDatesTaskers);
    setShowingOtherDates(true);
  };

  const detectLocation = async () => {
    if (typeof navigator === 'undefined' || !navigator.geolocation) {
      Alert.alert('Location', 'Geolocation is not supported in this browser');
      return;
    }
    setLoadingGeo(true);
    navigator.geolocation.getCurrentPosition(
      async (pos) => {
        try {
          const { latitude, longitude } = pos.coords;
          const res = await fetch(
            `https://nominatim.openstreetmap.org/reverse?format=json&lat=${latitude}&lon=${longitude}&accept-language=en`,
            { headers: { 'User-Agent': 'Ono-Fix/1.0' } }
          );
          const data = await res.json();
          const addr = data.address || {};
          const city = addr.city || addr.town || addr.village || addr.county || '';
          const street = addr.road || addr.pedestrian || '';
          const houseNumber = addr.house_number || '';
          const streetAddr = street ? `${street}${houseNumber ? ', ' + houseNumber : ''}` : '';
          setBooking(b => ({ ...b, city, address: streetAddr, lat: latitude, lng: longitude }));
        } catch {
          Alert.alert('Error', 'Could not determine the address');
        } finally {
          setLoadingGeo(false);
        }
      },
      () => {
        setLoadingGeo(false);
        Alert.alert('Location', 'Could not access your location. Please enter the address manually.');
      },
      { timeout: 10000, enableHighAccuracy: true, maximumAge: 0 }
    );
  };

  const searchAddress = async (query: string) => {
    if (query.length < 3) { setAddressSuggestions([]); return; }
    try {
      // No countrycodes restriction — support any country (US, UA, etc.)
      // addressdetails=1 returns structured address (city, town, county) for better city extraction
      const res = await fetch(
        `https://nominatim.openstreetmap.org/search?format=json&q=${encodeURIComponent(query)}&limit=5&accept-language=en&addressdetails=1`,
        { headers: { 'User-Agent': 'Ono-Fix/1.0' } }
      );
      const data = await res.json();
      setAddressSuggestions(data);
    } catch {
      setAddressSuggestions([]);
    }
  };

  const submitBooking = async () => {
    // Double-tap guard: ref is synchronous, state controls UI
    if (!booking.selectedTasker || submittingRef.current) return;

    // Gate: an unauthenticated guest cannot publish a task — the executor
    // would have no way to contact them and the order would never appear
    // in anyone's list. Send them to /register with a return-to flag so
    // they come back to this confirm step after sign-up and we publish then.
    if (!user) {
      try {
        // Persist the full booking — auto-submit will need every field
        if (typeof window !== 'undefined') {
          window.localStorage.setItem('pending_booking_draft', JSON.stringify(booking));
        }
      } catch { /* ignore */ }
      router.push('/register?next=/(tabs)&resume=booking');
      return;
    }

    submittingRef.current = true;
    setBookingSubmitting(true);

    // Final safety check (also done at the address step).
    const allowed = await ensureInServiceArea();
    if (!allowed) {
      submittingRef.current = false;
      setBookingSubmitting(false);
      return;
    }
    const gLat = booking.lat;
    const gLng = booking.lng;

    const tasker = booking.selectedTasker;
    const providerId = tasker.user_id || tasker.provider_id;
    const rate = tasker.profile?.hourly_rate || tasker.hourly_rate || 0;
    const primaryDate = booking.dates.length > 0 ? booking.dates[0] : booking.date;
    const fullAddress = `${booking.unit ? booking.address + ', ' + booking.unit : booking.address}, ${booking.city}, ${booking.state}${booking.zip ? ' ' + booking.zip : ''}`;

    if (!providerId) {
      submittingRef.current = false;
      setBookingSubmitting(false);
      showAlertWithButtons('Booking failed', 'We could not identify the selected pro. Please pick the pro again.', [{ text: 'OK' }]);
      return;
    }

    // Build notes with date/time info
    let notes = '';
    if ((booking as any)._anyDayTime) {
      notes = 'Any day and time works';
    } else if (booking.dates.length > 1) {
      notes = `Preferred dates: ${booking.dates.join(', ')}. Time: ${to12h(booking.timeFrom)}${booking.timeTo ? '–' + to12h(booking.timeTo) : ''}`;
    } else if (booking.timeTo) {
      notes = `Time: ${to12h(booking.timeFrom)}–${to12h(booking.timeTo)}`;
    }

    // Create the booking on the server AND WAIT for confirmation.
    // (Previously fire-and-forget: a server rejection — e.g. out of service
    // area or validation — still showed "success" locally, so the pro was
    // never actually booked and got no email/notification.)
    try {
      const created: any = await api.createBooking({
        title: booking.skillName,
        description: booking.taskDescription || booking.skillName,
        problem_photos: booking.photos.length > 0 ? booking.photos : undefined,
        provider_id: providerId,
        provider_hourly_rate: rate,
        category: booking.categoryId,
        address: fullAddress,
        city: booking.city,
        state: booking.state,
        unit: booking.unit || undefined,
        zip: booking.zip || undefined,
        latitude: gLat ?? booking.lat ?? undefined,
        longitude: gLng ?? booking.lng ?? undefined,
        date: primaryDate,
        time: booking.timeFrom || booking.time,
        notes: notes || undefined,
        total_price: rate,
      });

      addBooking({
        booking_id: created?.booking_id || `local_${Date.now()}`,
        client_id: user?.user_id || '',
        provider_id: providerId,
        service_id: '',
        date: primaryDate,
        time: booking.timeFrom || booking.time,
        address: fullAddress,
        status: created?.status || 'pending',
        total_price: created?.total_price ?? rate,
        payment_status: 'pending',
      });
      submittingRef.current = false;
      setBookingSubmitting(false);
      setStep('success');
    } catch (e: any) {
      submittingRef.current = false;
      setBookingSubmitting(false);
      const detail = e?.response?.data?.detail || e?.message;
      const msg = typeof detail === 'string' && detail && detail.length < 300 && !/^[\[{]/.test(detail) && !/^Request failed/.test(detail)
        ? detail
        : 'We couldn’t create your booking. Please check your details and try again.';
      showAlertWithButtons('Booking failed', msg, [{ text: 'OK' }]);
    }
  };

  // Merged list: hardcoded SKILL_CATEGORIES + admin-created DB-only ones.
  // Admin-created categories don't have predefined skills; we surface them
  // with a fallback icon and empty skills so the client can still book them.
  const mergedCategories = React.useMemo(() => {
    const builtinIds = new Set(SKILL_CATEGORIES.map(c => c.id));
    const dbOnly = dbCategories
      .filter((c: any) => c.is_active !== false)
      .filter((c: any) => !builtinIds.has(c.category_id || c.id))
      .map((c: any) => ({
        id: c.category_id || c.id,
        name: c.name || 'Category',
        icon: 'apps-outline' as const,
        color: '#475569',
        bg: '#f1f5f9',
        skills: [], // admin-created categories use generic "Describe your task" flow
      }));
    // "Other" stays last so the corporate card sits right next to it.
    const builtinMain = SKILL_CATEGORIES.filter(c => c.id !== 'other');
    const otherCat = SKILL_CATEGORIES.find(c => c.id === 'other')!;
    return [...builtinMain, ...dbOnly, otherCat];
  }, [dbCategories]);

  const filteredCategories = mergedCategories.filter(c =>
    (!forcedProvider || providerCats.length === 0 || providerCats.includes(c.id)) && (
    c.name.toLowerCase().includes(searchQuery.toLowerCase()) ||
    c.skills.some((s: string) => s.toLowerCase().includes(searchQuery.toLowerCase())))
  );

  // Deep link from blog articles: /?category=<id>&skill=<name> opens that category (and sub-service).
  const deepLinkDoneRef = useRef('');
  useEffect(() => {
    const catId = bookParams?.category as string | undefined;
    const key = `${catId}|${bookParams?.skill || ''}`;
    if (!catId || deepLinkDoneRef.current === key) return;
    const cat = mergedCategories.find(c => c.id === catId);
    if (!cat) return;
    deepLinkDoneRef.current = key;
    selectCategory(cat as any);
    const skill = bookParams?.skill as string | undefined;
    if (skill && cat.skills.includes(skill)) selectSkill(skill);
  }, [bookParams?.category, bookParams?.skill, mergedCategories]);

  // Deep link from a public tasker profile service button: opens the booking
  // form with this pro AND the chosen service already selected.
  const providerServiceDoneRef = useRef('');
  useEffect(() => {
    const pid = bookParams?.bookProvider as string | undefined;
    const serviceName = bookParams?.providerSkill as string | undefined;
    const catId = (bookParams?.providerCat as string | undefined) || '';
    if (!pid || !serviceName) return;
    const key = `${pid}|${catId}|${serviceName}`;
    if (providerServiceDoneRef.current === key) return;
    const cat = mergedCategories.find(c => c.id === catId) ||
      mergedCategories.find(c => (c.skills || []).some((s: string) => s.toLowerCase() === serviceName.toLowerCase()));
    if (!cat) return;
    providerServiceDoneRef.current = key;
    setBooking(b => ({ ...b, categoryId: cat.id, categoryName: cat.name, skillName: serviceName }));
    setStep('details');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [bookParams?.bookProvider, bookParams?.providerSkill, bookParams?.providerCat, mergedCategories]);


  // ── RENDER STEPS ──────────────────────────────────────────────────────────

  // STEP: HOME — category grid (landing for guests, dashboard-like for authed clients)
  if (step === 'home') {
    const isGuest = !user;
    const focusedScan = isStandalone && !showFullHome && !forcedProvider;
    const heroMode = isGuest && !focusedScan && !forcedProvider;
    const topTools = (
      <>
          {/* AI photo-first block — primary CTA, the first thing users see */}
          {heroMode && scanPhotos.length === 0 ? (
            <HowItWorksSteps
              onGallery={() => addScanPhoto(false)}
              onInstall={Platform.OS === 'web' && !isStandalone ? installApp : undefined}
            />
          ) : (
          <View style={s.aiBlock}>
            <View style={s.aiTitleRow}>
              <View style={{ flex: 1 }}>
                <Text style={s.aiBlockTitle}>Identify it with AI</Text>
                <Text style={s.aiBlockSub}>Snap the problem — AI finds the right pro.</Text>
              </View>
              {Platform.OS === 'web' && !isStandalone ? (
                <TouchableOpacity style={s.installBtn} onPress={installApp} disabled={installWaiting} data-testid="install-app-btn">
                  {installWaiting ? (
                    <ActivityIndicator size="small" color="#2563eb" />
                  ) : (
                    <Ionicons name="download-outline" size={14} color="#2563eb" />
                  )}
                  <Text style={s.installBtnText}>{installWaiting ? 'Preparing…' : 'Install app'}</Text>
                </TouchableOpacity>
              ) : null}
            </View>
            <View style={s.aiSteps}>
              <View style={s.aiStep}>
                <View style={[s.aiStepIcon, { backgroundColor: '#dbeafe' }]}><Ionicons name="camera" size={18} color="#2563eb" /></View>
                <Text style={s.aiStepText}>Take a photo</Text>
              </View>
              <Ionicons name="arrow-forward" size={13} color="#c7d2fe" />
              <View style={s.aiStep}>
                <View style={[s.aiStepIcon, { backgroundColor: '#ede9fe' }]}><Ionicons name="sparkles" size={18} color="#7c3aed" /></View>
                <Text style={s.aiStepText}>AI finds it</Text>
              </View>
              <Ionicons name="arrow-forward" size={13} color="#c7d2fe" />
              <View style={s.aiStep}>
                <View style={[s.aiStepIcon, { backgroundColor: '#dcfce7' }]}><Ionicons name="people" size={18} color="#16a34a" /></View>
                <Text style={s.aiStepText}>Get matched</Text>
              </View>
            </View>

            {scanPhotos.length > 0 && (
              <ScrollView horizontal showsHorizontalScrollIndicator={false} style={s.aiTray} contentContainerStyle={{ gap: 8, paddingVertical: 2 }}>
                {scanPhotos.map((p, i) => (
                  <View key={i} style={s.aiThumbWrap}>
                    <Image source={{ uri: `data:image/jpeg;base64,${p}` }} style={s.aiThumb} />
                    <TouchableOpacity style={s.aiThumbX} onPress={() => removeScanPhoto(i)} data-testid={`remove-scan-${i}`}>
                      <Ionicons name="close" size={12} color="#fff" />
                    </TouchableOpacity>
                  </View>
                ))}
                {scanPhotos.length < 5 && (
                  <TouchableOpacity style={s.aiThumbAdd} onPress={() => addScanPhoto(false)} data-testid="add-scan-more">
                    <Ionicons name="add" size={22} color="#2563eb" />
                  </TouchableOpacity>
                )}
              </ScrollView>
            )}

            <View style={s.aiBtnRow}>
              <TouchableOpacity style={s.aiPrimaryBtn} onPress={() => addScanPhoto(true)} data-testid="ai-take-photo-btn">
                <Ionicons name="camera" size={18} color="#fff" />
                <Text style={s.aiPrimaryBtnText}>Take a photo</Text>
              </TouchableOpacity>
              <TouchableOpacity style={s.aiGhostBtn} onPress={() => addScanPhoto(false)} data-testid="ai-gallery-btn">
                <Ionicons name="images-outline" size={18} color="#2563eb" />
                <Text style={s.aiGhostBtnText}>Gallery</Text>
              </TouchableOpacity>
            </View>
            {scanPhotos.length > 0 && (
              <TouchableOpacity style={s.aiAnalyzeBtn} onPress={analyzeScans} data-testid="ai-identify-btn">
                <Ionicons name="sparkles" size={16} color="#fff" />
                <Text style={s.aiAnalyzeBtnText}>Identify {scanPhotos.length > 1 ? `${scanPhotos.length} photos` : 'photo'} with AI</Text>
              </TouchableOpacity>
            )}
            <Text style={s.aiHint}>Add up to 5 photos · AI suggests a few options to choose from</Text>
          </View>
          )}

          {/* Search */}
          {!focusedScan && (
          <View style={s.searchBox}>
            <Ionicons name="search-outline" size={20} color="#9ca3af" />
            <TextInput
              ref={searchInputRef}
              style={s.searchInput}
              placeholder={isGuest ? 'Or search a service (e.g., furniture assembly)' : 'Search for a service...'}
              value={searchQuery}
              onChangeText={setSearchQuery}
              placeholderTextColor="#9ca3af"
            />
            {searchQuery ? (
              <TouchableOpacity onPress={() => setSearchQuery('')}>
                <Ionicons name="close-circle" size={20} color="#9ca3af" />
              </TouchableOpacity>
            ) : null}
            <TouchableOpacity
              style={s.searchCamBtn}
              onPress={() => addScanPhoto(true)}
              data-testid="search-photo-btn"
              accessibilityLabel="Take a photo to identify a service"
            >
              <Ionicons name="camera" size={18} color="#fff" />
            </TouchableOpacity>
          </View>
          )}
      </>
    );
    return (
      <View style={s.container}>
        <Head>
          <title>Ono-Fix — One Photo. One Solution. | AI Home Services in the US</title>
          <meta name="description" content="Snap a photo of any home problem — Ono-Fix AI identifies it and matches you with the right trusted local pro: plumbing, electrical, furniture assembly, cleaning, repairs and more." />
          <link rel="canonical" href="https://ono-fix.com/" />
          <meta property="og:title" content="Ono-Fix — One Photo. One Solution." />
          <meta property="og:url" content="https://ono-fix.com/" />
        </Head>
        {/* Header — focused scan header (installed PWA), landing hero for guests, greeting for clients */}
        {focusedScan ? (
          <View style={s.scanHeader}>
            <View style={s.scanLogo}>
              <Ionicons name="camera" size={26} color="#fff" />
            </View>
            <Text style={s.scanBrand}>Ono-Fix</Text>
            <Text style={s.scanTagline}>One Photo. One Solution.</Text>
          </View>
        ) : isGuest ? (
          <View style={s.heroHeader}>
            <View style={s.heroTopRow}>
              <View style={s.heroBrand}>
                <View style={[s.heroLogo, winW < 760 && { width: 30, height: 30, borderRadius: 8 }]}>
                  <Ionicons name="construct" size={winW < 760 ? 16 : 20} color="#fff" />
                </View>
                <Text style={[s.heroBrandText, winW < 760 && { fontSize: 18 }]}>Ono-Fix</Text>
              </View>
              <View style={s.heroAuthBtns}>
                <TouchableOpacity onPress={() => {
                  const el: any = searchInputRef.current;
                  el?.focus?.({ preventScroll: true });
                  if (Platform.OS !== 'web') return;
                  setTimeout(() => {
                    const node: any = document.activeElement;
                    if (!node?.getBoundingClientRect) return;
                    let p = node.parentElement;
                    while (p && !/(auto|scroll)/.test(getComputedStyle(p).overflowY)) p = p.parentElement;
                    if (p) p.scrollTop = p.scrollTop + node.getBoundingClientRect().top - p.getBoundingClientRect().top - 24;
                  }, 80);
                }} style={s.heroSearchBtn} data-testid="header-search-btn" accessibilityLabel="Search services">
                  <Ionicons name="search" size={winW < 760 ? 19 : 22} color="#0f172a" />
                </TouchableOpacity>
                <TouchableOpacity onPress={() => router.push('/login')} style={[s.heroLoginBtn, winW < 760 && { paddingHorizontal: 8, paddingVertical: 6 }]} data-testid="header-login-btn">
                  <Text style={[s.heroLoginBtnText, winW < 760 && { fontSize: 14 }]}>Log in</Text>
                </TouchableOpacity>
                <TouchableOpacity onPress={() => router.push('/register')} style={[s.heroSignupBtn, winW < 760 && { paddingHorizontal: 12, paddingVertical: 7, borderRadius: 10 }]} data-testid="header-signup-btn">
                  <Text style={[s.heroSignupBtnText, winW < 760 && { fontSize: 14 }]}>Sign up</Text>
                </TouchableOpacity>
              </View>
            </View>
          </View>
        ) : (
          <View style={s.header}>
            <View>
              <Text style={s.greeting}>Hi, {user?.full_name?.split(' ')[0] || user?.username || 'Client'} 👋</Text>
              <Text style={s.headerSub}>What do you need done today?</Text>
            </View>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: 12 }}>
              <TouchableOpacity
                onPress={() => router.push('/(tabs)/community' as any)}
                data-testid="open-blog-btn"
              >
                <Ionicons name="newspaper-outline" size={26} color="#111827" />
              </TouchableOpacity>
              <TouchableOpacity
                onPress={() => router.push('/notifications' as any)}
                data-testid="open-notifications-btn"
                style={{ position: 'relative' }}
              >
                <Ionicons name="notifications-outline" size={26} color="#111827" />
                {unreadNotifs > 0 && (
                  <View style={{
                    position: 'absolute', top: -2, right: -4,
                    backgroundColor: '#ef4444', borderRadius: 10,
                    minWidth: 18, height: 18, alignItems: 'center', justifyContent: 'center',
                    paddingHorizontal: 4,
                  }}>
                    <Text style={{ color: '#fff', fontSize: 10, fontWeight: '700' }}>
                      {unreadNotifs > 99 ? '99+' : unreadNotifs}
                    </Text>
                  </View>
                )}
              </TouchableOpacity>
              <TouchableOpacity onPress={() => router.push('/(tabs)/my-profile')}>
                {user?.picture ? (
                  <Image source={{ uri: user.picture }} style={s.headerAvatar} />
                ) : (
                  <View style={[s.headerAvatar, { backgroundColor: '#2563eb', alignItems: 'center', justifyContent: 'center' }]}>
                    <Ionicons name="person" size={20} color="#fff" />
                  </View>
                )}
              </TouchableOpacity>
            </View>
          </View>
        )}

        {!heroMode && topTools}

        {/* Category grid */}
        <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 16, paddingBottom: 32 }} showsVerticalScrollIndicator={false}>
          <PaymentReminderBanner />
          {heroMode && (
            <>
              <View style={{ marginHorizontal: -16, marginTop: -16 }}>
                <HeroCarousel
                  onIdentify={() => addScanPhoto(true)}
                  onRewards={() => router.push('/register')}
                  categories={mergedCategories.map(c => ({ id: c.id, name: dbCatById[c.id]?.name || c.name }))}
                  onCategory={(id) => { const c = mergedCategories.find(x => x.id === id); if (c) selectCategory(c as any); }}
                />
                {topTools}
              </View>
            </>
          )}
          {focusedScan ? (
            <TouchableOpacity
              style={s.browseAllBtn}
              onPress={() => setShowFullHome(true)}
              data-testid="browse-all-services-btn"
            >
              <Ionicons name="grid-outline" size={18} color="#2563eb" />
              <Text style={s.browseAllText}>Browse all services</Text>
            </TouchableOpacity>
          ) : (
          <>
          {forcedProvider ? (
            <View style={s.bookingProviderBanner} data-testid="booking-provider-banner">
              <Ionicons name="person-circle" size={22} color="#2563eb" />
              <View style={{ flex: 1 }}>
                <Text style={s.bookingProviderText}>Booking <Text style={{ fontWeight: '800' }}>{forcedProvider.name}</Text></Text>
                <Text style={s.bookingProviderHint}>Step 1: choose a category. Then pick one of {forcedProvider.name}'s available dates and finish the booking.</Text>
              </View>
              <TouchableOpacity onPress={() => { setForcedProvider(null); setProviderAvailableDays([]); setProviderDates([]); setProviderCats([]); setBooking(b => ({ ...b, selectedTasker: null })); }} data-testid="cancel-forced-provider">
                <Ionicons name="close-circle" size={20} color="#9ca3af" />
              </TouchableOpacity>
            </View>
          ) : null}
          <Text style={s.sectionTitle}>Choose a category</Text>
          <View style={s.grid}>
            {filteredCategories.map(cat => {
              const dbCat = dbCatById[cat.id];
              const displayName = dbCat?.name || cat.name;
              const localCover = LOCAL_COVERS[cat.id];
              const coverImage = dbCat?.image || FALLBACK_COVERS[cat.id] || coverByKeyword(displayName);
              if (localCover || coverImage) {
                // Premium card: real photo with gradient overlay + label
                return (
                  <TouchableOpacity
                    key={cat.id}
                    style={[s.catCardPhoto, winW >= 760 && { width: Math.floor((winW - 32 - 24) / 3), aspectRatio: 1.55 }]}
                    onPress={() => selectCategory(cat)}
                    activeOpacity={0.85}
                  >
                    <Image source={localCover || { uri: coverImage }} style={s.catCardPhotoImg} />
                    {Platform.OS === 'web'
                      ? React.createElement('div', { style: { position: 'absolute', inset: 0, backgroundImage: 'linear-gradient(180deg, rgba(15,23,42,0) 40%, rgba(15,23,42,0.78) 100%)' } })
                      : <View style={s.catCardPhotoOverlay} />}
                    <View style={s.catCardPhotoBadge}>
                      <Ionicons name={cat.icon} size={16} color={cat.color} />
                    </View>
                    <View style={s.catCardPhotoTextWrap}>
                      <Text style={s.catCardPhotoName} numberOfLines={2}>{displayName}</Text>
                      <Text style={s.catCardPhotoCount}>{cat.skills.length} services</Text>
                    </View>
                  </TouchableOpacity>
                );
              }
              // Fallback: clean icon card
              return (
                <TouchableOpacity key={cat.id} style={[s.catCard, { backgroundColor: cat.bg }]} onPress={() => selectCategory(cat)}>
                  <View style={[s.catIcon, { backgroundColor: cat.color + '22' }]}>
                    <Ionicons name={cat.icon} size={28} color={cat.color} />
                  </View>
                  <Text style={[s.catName, { color: cat.color }]}>{displayName}</Text>
                  <Text style={s.catCount}>{cat.skills.length} services</Text>
                </TouchableOpacity>
              );
            })}
            {searchQuery.trim() === '' ? (
              <TouchableOpacity
                style={[s.corpCard, winW >= 760 && { width: Math.floor((winW - 32 - 24) / 3), aspectRatio: 1.55 }]}
                activeOpacity={0.85}
                onPress={() => router.push('/corporate' as any)}
                data-testid="corporate-banner"
              >
                <Image source={require('../../assets/images/corp/property-managers.jpg')} style={s.corpCardImg} />
                {Platform.OS === 'web'
                  ? React.createElement('div', { style: { position: 'absolute', inset: 0, backgroundImage: 'linear-gradient(180deg, rgba(15,23,42,0) 40%, rgba(15,23,42,0.82) 100%)' } })
                  : <View style={s.corpCardOverlay} />}
                <View style={s.corpCardBadge}>
                  <Ionicons name="business" size={16} color="#1d4ed8" />
                </View>
                <View style={s.corpCardTextWrap}>
                  <Text style={s.corpCardName} numberOfLines={2}>For Property Managers</Text>
                  <Text style={s.corpCardCount}>One platform, many local pros</Text>
                </View>
              </TouchableOpacity>
            ) : null}
          </View>

          {searchQuery.trim() !== '' && filteredCategories.length === 0 ? (
            <View style={s.noResults} data-testid="search-no-results">
              <Ionicons name="search-outline" size={28} color="#9ca3af" />
              <Text style={s.noResultsTitle}>No services match “{searchQuery}”</Text>
              <Text style={s.noResultsSub}>Try a different word, or snap a photo and let AI identify it.</Text>
              <TouchableOpacity style={s.noResultsBtn} onPress={() => addScanPhoto(true)} data-testid="no-results-photo-btn">
                <Ionicons name="camera" size={16} color="#fff" />
                <Text style={s.noResultsBtnText}>Identify by photo</Text>
              </TouchableOpacity>
            </View>
          ) : null}

          {/* Popular tasks */}
          {searchQuery.trim() === '' ? (
          <>
          <RewardsBanner />
          <Text style={[s.sectionTitle, { marginTop: 24 }]}>Popular tasks</Text>
          {[
            { skill: 'IKEA furniture assembly', cat: SKILL_CATEGORIES[0], emoji: '🪑' },
            { skill: 'Regular cleaning', cat: SKILL_CATEGORIES[1], emoji: '🧹' },
            { skill: 'Minor repairs', cat: SKILL_CATEGORIES[2], emoji: '🔧' },
            { skill: 'Moving help', cat: SKILL_CATEGORIES[3], emoji: '📦' },
          ].map(item => (
            <TouchableOpacity key={item.skill} style={s.popularRow} onPress={() => {
              setBooking(b => ({ ...b, categoryId: item.cat.id, categoryName: item.cat.name, skillName: item.skill }));
              setStep('details');
            }}>
              <Text style={s.popularEmoji}>{item.emoji}</Text>
              <View style={{ flex: 1 }}>
                <Text style={s.popularName}>{item.skill}</Text>
                <Text style={s.popularCat}>{item.cat.name}</Text>
              </View>
              <Ionicons name="chevron-forward" size={18} color="#9ca3af" />
            </TouchableOpacity>
          ))}

          {/* How it works — landing only */}
          {isGuest ? (
            <View style={s.howItWorks}>
              <Text style={[s.sectionTitle, { marginTop: 24, marginBottom: 12 }]}>How it works</Text>
              <View style={s.stepRow}>
                <View style={[s.stepCircle, { backgroundColor: '#eff6ff' }]}>
                  <Text style={[s.stepNum, { color: '#2563eb' }]}>1</Text>
                </View>
                <View style={{ flex: 1 }}>
                  <Text style={s.stepTitleSm}>Describe the task</Text>
                  <Text style={s.stepDesc}>Choose a category and briefly describe what needs to be done.</Text>
                </View>
              </View>
              <View style={s.stepRow}>
                <View style={[s.stepCircle, { backgroundColor: '#f0fdf4' }]}>
                  <Text style={[s.stepNum, { color: '#16a34a' }]}>2</Text>
                </View>
                <View style={{ flex: 1 }}>
                  <Text style={s.stepTitleSm}>Choose a pro</Text>
                  <Text style={s.stepDesc}>Browse profiles, ratings, and prices — choose the best one.</Text>
                </View>
              </View>
              <View style={s.stepRow}>
                <View style={[s.stepCircle, { backgroundColor: '#fef3c7' }]}>
                  <Text style={[s.stepNum, { color: '#d97706' }]}>3</Text>
                </View>
                <View style={{ flex: 1 }}>
                  <Text style={s.stepTitleSm}>Book without registration</Text>
                  <Text style={s.stepDesc}>Confirm the booking — an invoice is created automatically.</Text>
                </View>
              </View>
            </View>
          ) : null}
          </>
          ) : null}
          </>
          )}
          {!focusedScan ? <SiteFooter /> : null}
        </ScrollView>
      </View>
    );
  }

  // STEP: SKILLS — list of skills in category
  if (step === 'photo_result') {
    const cands = photoResult?.candidates || [];
    const sel = cands[selectedCandidate] || photoResult || {};
    const det = sel?.detection || {};
    const est = sel?.estimate || {};
    const photos = booking.photos || [];
    return (
      <View style={s.container}>
        <View style={s.stepHeader}>
          <TouchableOpacity onPress={() => setStep('home')} style={s.backBtn} data-testid="photo-result-back">
            <Ionicons name="arrow-back" size={24} color="#111827" />
          </TouchableOpacity>
          <Text style={s.stepTitle}>AI suggestion</Text>
          <View style={{ width: 40 }} />
        </View>

        {analyzingPhoto || !photoResult ? (
          <View style={s.centered}>
            <ActivityIndicator size="large" color="#2563eb" />
            <Text style={{ marginTop: 12, color: '#6b7280' }}>Analyzing your photos…</Text>
          </View>
        ) : (
          <ScrollView contentContainerStyle={{ padding: 16, paddingBottom: 140 }}>
            {photos.length > 0 ? (
              <ScrollView horizontal showsHorizontalScrollIndicator={false} style={{ marginBottom: 14 }} contentContainerStyle={{ gap: 8 }}>
                {photos.map((p, i) => (
                  <Image key={i} source={{ uri: `data:image/jpeg;base64,${p}` }} style={s.photoStripImg} />
                ))}
              </ScrollView>
            ) : null}

            {cands.length > 1 && (
              <Text style={[s.sectionTitle, { marginTop: 0 }]}>Which one do you need? ({cands.length} options)</Text>
            )}
            {cands.map((c: any, i: number) => {
              const cd = c.detection || {};
              const ce = c.estimate || {};
              const active = i === selectedCandidate;
              return (
                <TouchableOpacity
                  key={i}
                  style={[s.candCard, active && s.candCardActive]}
                  onPress={() => chooseCandidate(i)}
                  data-testid={`candidate-${i}`}
                >
                  <View style={[s.candRadio, active && s.candRadioActive]}>
                    {active ? <Ionicons name="checkmark" size={13} color="#fff" /> : null}
                  </View>
                  <View style={{ flex: 1 }}>
                    <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' }}>
                      <Text style={s.candSkill} data-testid={i === selectedCandidate ? 'detected-skill' : undefined}>{cd.skill}</Text>
                      <View style={s.confBadge}><Text style={s.confBadgeText}>{Math.round((cd.confidence || 0) * 100)}%</Text></View>
                    </View>
                    <Text style={s.candCat}>{cd.category_name}</Text>
                    {cd.summary ? <Text style={s.candSummary}>{cd.summary}</Text> : null}
                    <Text style={s.candMeta}>{ce.hours_label} · ${ce.price_min}–${ce.price_max}</Text>
                  </View>
                </TouchableOpacity>
              );
            })}

            <View style={s.catEditWrap}>
              <Text style={s.catEditLabel}>Category</Text>
              <TouchableOpacity style={s.catEditBtn} onPress={() => setShowCatPicker(v => !v)} data-testid="ai-category-edit">
                <Text style={s.catEditValue}>{booking.categoryName || det.category_name || 'Select category'}</Text>
                <Ionicons name={showCatPicker ? 'chevron-up' : 'chevron-down'} size={18} color="#2563eb" />
              </TouchableOpacity>
              {showCatPicker && (
                <View style={s.catPicker}>
                  <Text style={s.catPickerHint}>Wrong category? Pick the right one:</Text>
                  {SKILL_CATEGORIES.map(c => {
                    const active = (booking.categoryId || det.category_id) === c.id;
                    return (
                      <TouchableOpacity
                        key={c.id}
                        style={[s.catPickerItem, active && s.catPickerItemActive]}
                        onPress={() => changeCategory(c.id, c.name)}
                        data-testid={`ai-category-${c.id}`}
                      >
                        <Ionicons name={c.icon} size={18} color={c.color} />
                        <Text style={[s.catPickerText, active && { color: c.color, fontWeight: '700' }]}>{c.name}</Text>
                        {active ? <Ionicons name="checkmark" size={16} color={c.color} style={{ marginLeft: 'auto' }} /> : null}
                      </TouchableOpacity>
                    );
                  })}
                </View>
              )}
            </View>

            <View style={s.estRow}>
              <View style={s.estTile}>
                <Ionicons name="time-outline" size={20} color="#2563eb" />
                <Text style={s.estLabel}>Estimated time</Text>
                <Text style={s.estValue} data-testid="estimate-time">{est.hours_label}</Text>
              </View>
              <View style={s.estTile}>
                <Ionicons name="cash-outline" size={20} color="#16a34a" />
                <Text style={s.estLabel}>Estimated price</Text>
                <Text style={s.estValue} data-testid="estimate-price">${est.price_min}–${est.price_max}</Text>
              </View>
            </View>
            <Text style={s.estNote}>Final price depends on the pro's rate and actual hours worked.</Text>

            <Text style={s.sectionTitle}>Available pros</Text>
            {loadingTaskers ? (
              <ActivityIndicator color="#2563eb" style={{ marginVertical: 16 }} />
            ) : taskers.length > 0 ? (
              taskers.slice(0, 3).map((tasker, idx) => {
                const profile = tasker.profile || {};
                const rate = tasker.final_hourly_rate
                  ? Math.round(tasker.final_hourly_rate)
                  : Math.round((profile.hourly_rate || tasker.hourly_rate || 25) * 1.15);
                const rating = tasker.average_rating || tasker.rating || 0;
                const displayName = tasker.name || tasker.full_name || tasker.username || 'Pro';
                return (
                  <TouchableOpacity
                    key={tasker.user_id || idx}
                    style={s.proMini}
                    data-testid={`photo-pro-${idx}`}
                    onPress={() => { setBooking(b => ({ ...b, selectedTasker: tasker })); setStep('tasker_profile'); }}
                  >
                    <View style={[s.taskerAvatar, { backgroundColor: '#2563eb', alignItems: 'center', justifyContent: 'center', width: 44, height: 44 }]}>
                      <Text style={{ color: '#fff', fontWeight: '700' }}>{displayName[0]?.toUpperCase()}</Text>
                    </View>
                    <View style={{ flex: 1, marginLeft: 12 }}>
                      <Text style={s.taskerName}>{displayName}</Text>
                      <Text style={{ color: '#6b7280', fontSize: 12 }}>{rating > 0 ? `★ ${rating.toFixed(1)}` : 'New'} · ${rate}/hr</Text>
                    </View>
                    <Ionicons name="chevron-forward" size={20} color="#d1d5db" />
                  </TouchableOpacity>
                );
              })
            ) : (
              <View style={s.proEmpty}>
                <Ionicons name="location-outline" size={22} color="#9ca3af" />
                <Text style={s.proEmptyText}>Set your address in the next step to see available pros near you.</Text>
              </View>
            )}
          </ScrollView>
        )}

        {!analyzingPhoto && photoResult && (
          <View style={s.bottomBar}>
            <TouchableOpacity style={s.nextBtn} onPress={() => setStep('address')} data-testid="photo-book-btn">
              <Text style={s.nextBtnText}>Book this service</Text>
            </TouchableOpacity>
            <TouchableOpacity style={s.secondaryBtn} onPress={() => setStep('skills')} data-testid="photo-choose-manual">
              <Text style={s.secondaryBtnText}>Choose manually</Text>
            </TouchableOpacity>
          </View>
        )}
      </View>
    );
  }

  if (step === 'skills') {
    const cat = SKILL_CATEGORIES.find(c => c.id === booking.categoryId)!;
    return (
      <View style={s.container}>
        <View style={s.stepHeader}>
          <TouchableOpacity onPress={goBack} style={s.backBtn}>
            <Ionicons name="arrow-back" size={24} color="#111827" />
          </TouchableOpacity>
          <Text style={s.stepTitle}>{cat.name}</Text>
          <View style={{ width: 40 }} />
        </View>
        <ScrollView contentContainerStyle={{ padding: 16, paddingBottom: 32 }}>
          <Text style={s.stepSubtitle}>What service do you need?</Text>
          {cat.skills.map(skill => (
            <TouchableOpacity key={skill} style={s.skillRow} onPress={() => selectSkill(skill)}>
              <View style={[s.skillDot, { backgroundColor: cat.color }]} />
              <Text style={s.skillRowText}>{skill}</Text>
              <Ionicons name="chevron-forward" size={18} color="#9ca3af" />
            </TouchableOpacity>
          ))}
        </ScrollView>
      </View>
    );
  }

  // STEP: DETAILS — task description
  if (step === 'details') {
    return (
      <View style={s.container}>
        <View style={s.stepHeader}>
          <TouchableOpacity onPress={goBack} style={s.backBtn}>
            <Ionicons name="arrow-back" size={24} color="#111827" />
          </TouchableOpacity>
          <Text style={s.stepTitle}>Task details</Text>
          <View style={{ width: 40 }} />
        </View>
        <ScrollView contentContainerStyle={{ padding: 20, paddingBottom: 32 }}>
          <View style={s.selectedSkillBadge}>
            <Ionicons name="checkmark-circle" size={18} color="#2563eb" />
            <Text style={s.selectedSkillText}>{booking.skillName}</Text>
          </View>
          <Text style={s.fieldLabel}>Describe the task</Text>
          <TextInput
            style={[s.textArea]}
            placeholder="E.g., Need to assemble an IKEA FRIHETEN sofa, all parts and instructions are available..."
            value={booking.taskDescription}
            onChangeText={v => setBooking(b => ({ ...b, taskDescription: v }))}
            multiline
            numberOfLines={5}
            textAlignVertical="top"
            placeholderTextColor="#9ca3af"
          />
          <Text style={s.hint}>The more detailed the description, the more accurately the pro can estimate the task</Text>

          {/* Photo upload section */}
          <Text style={[s.fieldLabel, { marginTop: 20 }]}>Problem photos (optional)</Text>
          <Text style={[s.hint, { marginBottom: 12 }]}>Add up to 5 photos so the pro understands the task better</Text>
          <View style={s.photosRow}>
            {booking.photos.map((photo, idx) => (
              <View key={idx} style={s.photoThumbWrap}>
                <Image source={{ uri: `data:image/jpeg;base64,${photo}` }} style={s.photoThumb} />
                <TouchableOpacity
                  style={s.photoRemoveBtn}
                  onPress={() => setBooking(b => ({ ...b, photos: b.photos.filter((_, i) => i !== idx) }))}
                >
                  <Ionicons name="close-circle" size={20} color="#ef4444" />
                </TouchableOpacity>
              </View>
            ))}
            {booking.photos.length < 5 && (
              Platform.OS === 'web' ? (
                <View style={s.photoAddBtn}>
                  {/* Hidden file input for web */}
                  <input
                    type="file"
                    accept="image/*"
                    multiple
                    capture={undefined}
                    style={{
                      position: 'absolute', top: 0, left: 0, width: '100%', height: '100%',
                      opacity: 0, cursor: 'pointer', zIndex: 10,
                    }}
                    onChange={async (e: any) => {
                      const files: File[] = Array.from(e.target.files || []);
                      const remaining = 5 - booking.photos.length;
                      const toProcess = files.slice(0, remaining);
                      const base64s: string[] = [];
                      for (const file of toProcess) {
                        await new Promise<void>((resolve) => {
                          const reader = new FileReader();
                          reader.onload = (ev) => {
                            const result = ev.target?.result as string;
                            // result is data:image/...;base64,XXXX — strip prefix
                            const b64 = result.split(',')[1];
                            if (b64) base64s.push(b64);
                            resolve();
                          };
                          reader.readAsDataURL(file);
                        });
                      }
                      if (base64s.length > 0) {
                        setBooking(b => ({ ...b, photos: [...b.photos, ...base64s].slice(0, 5) }));
                      }
                      e.target.value = '';
                    }}
                  />
                  <Ionicons name="camera-outline" size={28} color="#2563eb" />
                  <Text style={s.photoAddText}>Add{booking.photos.length > 0 ? ' more' : ''}</Text>
                </View>
              ) : (
                <TouchableOpacity
                  style={s.photoAddBtn}
                  onPress={() => {
                    Alert.alert('Add photo', 'Choose a source', [
                      {
                        text: 'Camera',
                        onPress: async () => {
                          const perm = await ImagePicker.requestCameraPermissionsAsync();
                          if (!perm.granted) { Alert.alert('Error', 'Camera access is required'); return; }
                          const result = await ImagePicker.launchCameraAsync({
                            mediaTypes: ImagePicker.MediaTypeOptions.Images,
                            allowsEditing: true, quality: 0.6, base64: true,
                          });
                          if (!result.canceled && result.assets[0].base64) {
                            setBooking(b => ({ ...b, photos: [...b.photos, result.assets[0].base64!] }));
                          }
                        },
                      },
                      {
                        text: 'Gallery',
                        onPress: async () => {
                          const perm = await ImagePicker.requestMediaLibraryPermissionsAsync();
                          if (!perm.granted) { Alert.alert('Error', 'Gallery access is required'); return; }
                          const result = await ImagePicker.launchImageLibraryAsync({
                            mediaTypes: ImagePicker.MediaTypeOptions.Images,
                            allowsMultipleSelection: true, selectionLimit: 5 - booking.photos.length,
                            quality: 0.6, base64: true,
                          });
                          if (!result.canceled) {
                            const newPhotos = result.assets.filter(a => a.base64).map(a => a.base64!);
                            setBooking(b => ({ ...b, photos: [...b.photos, ...newPhotos].slice(0, 5) }));
                          }
                        },
                      },
                      { text: 'Cancel', style: 'cancel' },
                    ]);
                  }}
                >
                  <Ionicons name="camera-outline" size={28} color="#2563eb" />
                  <Text style={s.photoAddText}>Add{booking.photos.length > 0 ? ' more' : ''}</Text>
                </TouchableOpacity>
              )
            )}
          </View>
        </ScrollView>
        <View style={s.bottomBar}>
          <TouchableOpacity
            style={[s.nextBtn, !booking.taskDescription.trim() && s.nextBtnDisabled]}
            disabled={!booking.taskDescription.trim()}
            onPress={() => setStep('address')}
          >
            <Text style={s.nextBtnText}>Next — Address</Text>
            <Ionicons name="arrow-forward" size={20} color="#fff" />
          </TouchableOpacity>
        </View>
      </View>
    );
  }

  // STEP: ADDRESS
  if (step === 'address') {
    return (
      <View style={s.container}>
        <View style={s.stepHeader}>
          <TouchableOpacity onPress={goBack} style={s.backBtn}>
            <Ionicons name="arrow-back" size={24} color="#111827" />
          </TouchableOpacity>
          <Text style={s.stepTitle}>Address</Text>
          <View style={{ width: 40 }} />
        </View>
        <ScrollView contentContainerStyle={{ padding: 20, paddingBottom: 280 }} keyboardShouldPersistTaps="handled" showsVerticalScrollIndicator={false}>
          <Text style={s.stepSubtitle}>Where does the task need to be done?</Text>

          {/* Geolocation button */}
          <TouchableOpacity
            style={[s.geoBtn, loadingGeo && { opacity: 0.6 }]}
            onPress={detectLocation}
            disabled={loadingGeo}
          >
            {loadingGeo
              ? <ActivityIndicator size="small" color="#2563eb" />
              : <Ionicons name="locate-outline" size={20} color="#2563eb" />
            }
            <Text style={s.geoBtnText}>
              {loadingGeo ? 'Detecting your location...' : 'Detect my location'}
            </Text>
          </TouchableOpacity>

          {/* Saved addresses — quick fill for returning clients */}
          {savedAddresses.length > 0 ? (
            <View style={s.savedBox} data-testid="saved-addresses-block">
              <Text style={s.savedTitle}>Use a saved address</Text>
              {savedAddresses.map((a: any) => {
                const selected = booking.address === (a.street || a.address || '')
                  && booking.zip === (a.zip || '') && booking.city === (a.city || '');
                const line = [a.street || a.address, a.unit, a.city, a.state, a.zip].filter(Boolean).join(', ');
                return (
                  <TouchableOpacity
                    key={a.id || line}
                    style={[s.savedRow, selected && s.savedRowActive]}
                    data-testid={`saved-address-${a.id || 'item'}`}
                    onPress={() => setBooking(b => ({
                      ...b,
                      address: a.street || a.address || '',
                      city: a.city || '',
                      state: a.state || b.state,
                      unit: a.unit || '',
                      zip: a.zip || '',
                    }))}
                  >
                    <Ionicons
                      name={selected ? 'checkmark-circle' : 'ellipse-outline'}
                      size={20}
                      color={selected ? '#2563eb' : '#9ca3af'}
                    />
                    <View style={{ flex: 1, marginLeft: 10 }}>
                      <Text style={s.savedLabel}>{a.label || 'My address'}</Text>
                      <Text style={s.savedLine} numberOfLines={1}>{line}</Text>
                    </View>
                  </TouchableOpacity>
                );
              })}
            </View>
          ) : null}

          {/* 1. State */}
          <Text style={s.fieldLabel}>State</Text>
          <TouchableOpacity
            style={s.selectField}
            onPress={() => setStateModalVisible(true)}
            data-testid="booking-state-select"
          >
            <Ionicons name="map-outline" size={18} color="#6b7280" />
            <Text style={s.selectFieldText}>{booking.state || 'Select a state'}</Text>
            <Ionicons name="chevron-down" size={18} color="#9ca3af" />
          </TouchableOpacity>

          {/* 2. City */}
          <Text style={s.fieldLabel}>City</Text>
          <ScrollView horizontal showsHorizontalScrollIndicator={false} style={{ marginBottom: 8 }}>
            <View style={[s.chipsRow, { flexWrap: 'nowrap' }]}>
              {(() => {
                const list = STATE_CITIES[booking.state] || [];
                return ipCity && ipCity.region === booking.state ? [ipCity.city, ...list.filter(c => c !== ipCity.city)].slice(0, 6) : list;
              })().map(city => (
                <TouchableOpacity key={city} style={[s.chip, booking.city === city && s.chipActive]} onPress={() => setBooking(b => ({ ...b, city }))}>
                  <Text style={[s.chipText, booking.city === city && s.chipTextActive]}>{city}</Text>
                </TouchableOpacity>
              ))}
            </View>
          </ScrollView>
          <TextInput
            style={[s.input, { marginTop: 8 }]}
            placeholder="or type a city..."
            value={booking.city}
            onChangeText={v => setBooking(b => ({ ...b, city: v }))}
            placeholderTextColor="#9ca3af"
            data-testid="booking-city-input"
          />

          {/* 3. Street and number */}
          <Text style={s.fieldLabel}>Street and number</Text>
          <AddressAutocomplete
            value={booking.address}
            placeholder="123 Main St"
            testID="booking-address-input"
            city={booking.city}
            state={booking.state}
            onChangeText={v => setBooking(b => ({ ...b, address: v }))}
            onSelect={(formatted, parts) => {
              setBooking(b => ({
                ...b,
                address: parts.line1 || formatted,
                city: parts.city || b.city,
                state: parts.state || b.state,
                zip: parts.postal_code || b.zip,
                lat: parts.lat ?? b.lat,
                lng: parts.lon ?? b.lng,
              }));
            }}
          />

          {/* 4. Apartment / Unit (optional) */}
          <Text style={s.fieldLabel}>Apt / Unit / Floor (optional)</Text>
          <TextInput
            style={s.input}
            placeholder="e.g., Apt 4B, Unit 12, Floor 3"
            value={booking.unit}
            onChangeText={v => setBooking(b => ({ ...b, unit: v }))}
            placeholderTextColor="#9ca3af"
            data-testid="booking-unit-input"
          />

          {/* 5. ZIP code */}
          <Text style={s.fieldLabel}>ZIP code</Text>
          <TextInput
            style={s.input}
            placeholder="e.g., 60601"
            value={booking.zip}
            onChangeText={v => setBooking(b => ({ ...b, zip: v }))}
            placeholderTextColor="#9ca3af"
            keyboardType="numeric"
            data-testid="booking-zip-input"
          />
        </ScrollView>

        {/* State picker modal */}
        <Modal visible={stateModalVisible} transparent animationType="slide" onRequestClose={() => setStateModalVisible(false)}>
          <TouchableOpacity style={s.modalOverlay} activeOpacity={1} onPress={() => setStateModalVisible(false)}>
            <View style={s.stateSheet}>
              <View style={s.stateSheetHeader}>
                <Text style={s.stateSheetTitle}>Select state</Text>
                <TouchableOpacity onPress={() => setStateModalVisible(false)} data-testid="state-modal-close">
                  <Ionicons name="close" size={24} color="#111827" />
                </TouchableOpacity>
              </View>
              <ScrollView style={{ maxHeight: 420 }}>
                {US_STATES.map(st => (
                  <TouchableOpacity
                    key={st}
                    style={[s.stateRow, booking.state === st && { backgroundColor: '#eff6ff' }]}
                    onPress={() => { setBooking(b => ({ ...b, state: st })); setStateModalVisible(false); }}
                    data-testid={`state-option-${st}`}
                  >
                    <Text style={[s.stateRowText, booking.state === st && { color: '#2563eb', fontWeight: '700' }]}>{st}</Text>
                    {booking.state === st ? <Ionicons name="checkmark" size={20} color="#2563eb" /> : null}
                  </TouchableOpacity>
                ))}
              </ScrollView>
            </View>
          </TouchableOpacity>
        </Modal>
        <View style={s.bottomBar}>
          <TouchableOpacity
            style={[s.nextBtn, (!booking.address.trim() || !booking.city.trim() || !booking.state || checkingArea) && s.nextBtnDisabled]}
            disabled={!booking.address.trim() || !booking.city.trim() || !booking.state || checkingArea}
            onPress={async () => {
              setAddressSuggestions([]);
              setCheckingArea(true);
              const ok = await ensureInServiceArea();
              setCheckingArea(false);
              if (ok) setStep('datetime');
            }}
            data-testid="address-continue-btn"
          >
            <Text style={s.nextBtnText}>{checkingArea ? 'Checking location…' : 'Next — Date & time'}</Text>
            <Ionicons name="arrow-forward" size={20} color="#fff" />
          </TouchableOpacity>
        </View>
      </View>
    );
  }

  // STEP: DATE & TIME
  if (step === 'datetime') {
    // Provider-style calendar: week strip + time grid
    const HOUR_HEIGHT = 56;
    const GRID_START = 7; // 07:00
    const GRID_END = 22;  // 22:00
    const GRID_HOURS = Array.from({ length: GRID_END - GRID_START + 1 }, (_, i) => i + GRID_START);
    const ALL_TIMES = Array.from({ length: 48 }, (_, i) => `${String(Math.floor(i / 2)).padStart(2, '0')}:${i % 2 === 0 ? '00' : '30'}`);

    // Selected day index (0=today) — state is declared at top of component (Rules of Hooks)
    const selectedDateObj = dates[calDayIdx];
    const selectedDateVal = selectedDateObj?.value || '';
    const isDateSelected = booking.dates.includes(selectedDateVal);

    // Booking a specific pro: only their working hours, minus already-booked times.
    const proDay = forcedProvider && providerSchedule?.has_schedule ? providerSchedule.dates?.[selectedDateVal] : null;
    const proHours: { start: string; end: string }[] = proDay?.hours || [];
    const proBusy: { start: string; end: string }[] = proDay?.busy || [];
    const nowHM = (() => { const n = new Date(); return `${String(n.getHours()).padStart(2, '0')}:${String(n.getMinutes()).padStart(2, '0')}`; })();
    const isToday = selectedDateVal === dates[0]?.value;
    const startOk = (t: string) => proHours.some(h => h.start <= t && t < h.end)
      && !proBusy.some(b => b.start <= t && t < b.end) && (!isToday || t > nowHM);
    const CAL_TIMES = proDay
      ? ALL_TIMES.filter(startOk)
      : ALL_TIMES.filter(t => t >= `${String(GRID_START).padStart(2, '0')}:00` && t < `${GRID_END}:00`);
    // End must stay inside the same working block and before the next booked time.
    const endOptions = (() => {
      if (!proDay) return CAL_TIMES.filter(t => !booking.timeFrom || t > booking.timeFrom);
      const from = booking.timeFrom;
      if (!from) return [];
      const block = proHours.find(h => h.start <= from && from < h.end);
      if (!block) return [];
      const nextBusy = proBusy.map(b => b.start).filter(st => st > from).sort()[0];
      const limit = [block.end, nextBusy].filter(Boolean).sort()[0] as string;
      return ALL_TIMES.filter(t => t > from && t <= limit);
    })();

    const toggleCalDate = (val: string) => {
      if (forcedProvider) {
        // One specific pro → one day (their hours differ per day).
        setBooking(b => (b.dates.includes(val)
          ? { ...b, dates: [], date: '', timeFrom: '', timeTo: '', time: '' }
          : { ...b, dates: [val], date: val, timeFrom: '', timeTo: '', time: '' }));
        return;
      }
      setBooking(b => {
        const already = b.dates.includes(val);
        const newDates = already ? b.dates.filter(d => d !== val) : [...b.dates, val];
        return { ...b, dates: newDates, date: newDates[0] || '' };
      });
    };

    const selectTimeFrom = (t: string) => {
      if (forcedProvider) {
        setBooking(b => ({ ...b, dates: [selectedDateVal], date: selectedDateVal, timeFrom: t, time: t, timeTo: '' }));
        return;
      }
      // If no date selected yet, auto-select current day
      if (!isDateSelected) toggleCalDate(selectedDateVal);
      setBooking(b => ({ ...b, timeFrom: t, time: t }));
    };

    const selectTimeTo = (t: string) => {
      setBooking(b => ({ ...b, timeTo: t }));
    };

    const canProceed = anyDayTime || (booking.dates.length > 0 && !!booking.timeFrom);

    return (
      <View style={s.container}>
        {/* Header */}
        <View style={s.stepHeader}>
          <TouchableOpacity onPress={goBack} style={s.backBtn}>
            <Ionicons name="arrow-back" size={24} color="#111827" />
          </TouchableOpacity>
          <Text style={s.stepTitle}>Date & time</Text>
          <View style={{ width: 40 }} />
        </View>

        {forcedProvider && (providerAvailableDays.length > 0 || providerDates.length > 0) ? (
          <View style={{ backgroundColor: '#eff6ff', paddingHorizontal: 16, paddingVertical: 8, borderBottomWidth: 1, borderBottomColor: '#dbeafe' }} data-testid="available-days-hint">
            <Text style={{ fontSize: 12, color: '#1e40af' }}>
              Showing {forcedProvider.name}'s available days only — greyed-out days are off.
            </Text>
          </View>
        ) : null}

        {/* Week strip */}
        <View style={{
          flexDirection: 'row', paddingHorizontal: 8, paddingVertical: 8,
          backgroundColor: '#fff', borderBottomWidth: 1, borderBottomColor: '#f3f4f6'
        }}>
          {forcedProvider ? (
            <TouchableOpacity disabled={calDayIdx < 7} onPress={() => setCalDayIdx(Math.max(0, calDayIdx - 7))} style={{ justifyContent: 'center', paddingHorizontal: 2, opacity: calDayIdx < 7 ? 0.25 : 1 }} data-testid="cal-prev-week">
              <Ionicons name="chevron-back" size={18} color="#2563eb" />
            </TouchableOpacity>
          ) : null}
          {dates.slice(calDayIdx >= 7 ? 7 : 0, calDayIdx >= 7 ? 14 : 7).map((d, j) => {
            const i = (calDayIdx >= 7 ? 7 : 0) + j;
            const isSel = i === calDayIdx;
            const hasTime = booking.dates.includes(d.value);
            const restrictDays = forcedProvider && (providerAvailableDays.length > 0 || providerDates.length > 0);
            const dayAllowed = !restrictDays || (providerDates.length > 0
              ? providerDates.includes(d.value)
              : providerAvailableDays.includes(new Date(d.value + 'T00:00:00').getDay()));
            return (
              <TouchableOpacity
                key={d.value}
                disabled={!dayAllowed}
                onPress={() => setCalDayIdx(i)}
                style={[{
                  flex: 1, alignItems: 'center', paddingVertical: 8, borderRadius: 12,
                  backgroundColor: isSel ? '#2563eb' : 'transparent',
                  marginHorizontal: 2, opacity: dayAllowed ? 1 : 0.35,
                }]}
              >
                <Text style={{ fontSize: 11, color: isSel ? '#fff' : '#6b7280', fontWeight: '500', marginBottom: 2 }}>
                  {d.dayName}
                </Text>
                <Text style={{
                  fontSize: 16, fontWeight: '700',
                  color: isSel ? '#fff' : (!dayAllowed ? '#d1d5db' : (i === 0 ? '#2563eb' : '#111827'))
                }}>
                  {d.dayNum}
                </Text>
                {hasTime && (
                  <View style={{
                    width: 6, height: 6, borderRadius: 3,
                    backgroundColor: isSel ? '#fff' : '#2563eb',
                    marginTop: 3
                  }} />
                )}
              </TouchableOpacity>
            );
          })}
          {forcedProvider ? (
            <TouchableOpacity disabled={calDayIdx >= 7} onPress={() => {
              const nxt = dates.findIndex((d, k) => k >= 7 && (providerDates.length ? providerDates.includes(d.value) : true));
              setCalDayIdx(nxt >= 0 ? nxt : 7);
            }} style={{ justifyContent: 'center', paddingHorizontal: 2, opacity: calDayIdx >= 7 ? 0.25 : 1 }} data-testid="cal-next-week">
              <Ionicons name="chevron-forward" size={18} color="#2563eb" />
            </TouchableOpacity>
          ) : null}
        </View>

        {/* Day label + date toggle */}
        <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingHorizontal: 16, paddingVertical: 10, backgroundColor: '#fff' }}>
          <Text style={{ fontSize: 15, fontWeight: '700', color: '#111827' }}>
            {selectedDateObj?.dayName} {selectedDateObj?.label}
          </Text>
          <TouchableOpacity
            onPress={() => toggleCalDate(selectedDateVal)}
            style={[{
              paddingHorizontal: 14, paddingVertical: 6, borderRadius: 20,
              borderWidth: 1.5,
              borderColor: isDateSelected ? '#2563eb' : '#d1d5db',
              backgroundColor: isDateSelected ? '#eff6ff' : '#fff',
              flexDirection: 'row', alignItems: 'center', gap: 4
            }]}
          >
            {isDateSelected && <Ionicons name="checkmark" size={14} color="#2563eb" />}
            <Text style={{ fontSize: 13, fontWeight: '600', color: isDateSelected ? '#2563eb' : '#6b7280' }}>
              {isDateSelected ? 'Selected' : 'Select a day'}
            </Text>
          </TouchableOpacity>
        </View>

        {/* Time range selector: from / to */}
        <ScrollView style={{ flex: 1 }} contentContainerStyle={{ paddingBottom: 20 }}>
          {/* Two-column header */}
          <View style={{ flexDirection: 'row', paddingHorizontal: 16, paddingTop: 12, paddingBottom: 6, gap: 8 }}>
            <View style={{ flex: 1, alignItems: 'center' }}>
              <Text style={{ fontSize: 13, fontWeight: '700', color: '#374151' }}>From (start)</Text>
              {booking.timeFrom ? (
                <View style={{ backgroundColor: '#2563eb', borderRadius: 8, paddingHorizontal: 12, paddingVertical: 4, marginTop: 4 }}>
                  <Text style={{ color: '#fff', fontWeight: '700', fontSize: 15 }}>{to12h(booking.timeFrom)}</Text>
                </View>
              ) : (
                <Text style={{ fontSize: 12, color: '#9ca3af', marginTop: 4 }}>not selected</Text>
              )}
            </View>
            <View style={{ width: 1, backgroundColor: '#e5e7eb' }} />
            <View style={{ flex: 1, alignItems: 'center' }}>
              <Text style={{ fontSize: 13, fontWeight: '700', color: '#374151' }}>To (end)</Text>
              {booking.timeTo ? (
                <View style={{ backgroundColor: '#059669', borderRadius: 8, paddingHorizontal: 12, paddingVertical: 4, marginTop: 4 }}>
                  <Text style={{ color: '#fff', fontWeight: '700', fontSize: 15 }}>{to12h(booking.timeTo)}</Text>
                </View>
              ) : (
                <Text style={{ fontSize: 12, color: '#9ca3af', marginTop: 4 }}>not selected</Text>
              )}
            </View>
          </View>
          <View style={{ height: 1, backgroundColor: '#e5e7eb', marginHorizontal: 16, marginBottom: 8 }} />

          {proDay ? (
            <View style={{ marginHorizontal: 16, marginBottom: 8, padding: 10, borderRadius: 10, backgroundColor: CAL_TIMES.length ? '#ecfdf5' : '#fef2f2' }} data-testid="pro-hours-hint">
              <Text style={{ fontSize: 12, color: CAL_TIMES.length ? '#065f46' : '#991b1b', fontWeight: '600' }}>
                {CAL_TIMES.length
                  ? `${forcedProvider?.name || 'Pro'} works: ${proHours.map(h => `${to12h(h.start)} – ${to12h(h.end)}`).join(', ')}${proBusy.length ? ' · booked times are hidden' : ''}`
                  : `${forcedProvider?.name || 'Pro'} has no free time on this day — pick another date.`}
              </Text>
            </View>
          ) : null}
          {/* Two-column time slots */}
          <View style={{ flexDirection: 'row', paddingHorizontal: 16, gap: 8 }}>
            {/* FROM column */}
            <View style={{ flex: 1 }}>
              {CAL_TIMES.map((t) => {
                const isFrom = booking.timeFrom === t;
                return (
                  <TouchableOpacity
                    key={`from-${t}`}
                    onPress={() => selectTimeFrom(t)}
                    style={[{
                      paddingVertical: 10, paddingHorizontal: 8, marginBottom: 4,
                      borderRadius: 10, alignItems: 'center',
                      backgroundColor: isFrom ? '#2563eb' : '#f3f4f6',
                      borderWidth: isFrom ? 0 : 1,
                      borderColor: '#e5e7eb',
                    }]}
                  >
                    <Text style={{ fontSize: 13, fontWeight: isFrom ? '700' : '500', color: isFrom ? '#fff' : '#374151' }}>{to12h(t)}</Text>
                  </TouchableOpacity>
                );
              })}
            </View>
            {/* TO column */}
            <View style={{ flex: 1 }}>
              {endOptions.map((t) => {
                const isTo = booking.timeTo === t;
                return (
                  <TouchableOpacity
                    key={`to-${t}`}
                    onPress={() => selectTimeTo(t)}
                    style={[{
                      paddingVertical: 10, paddingHorizontal: 8, marginBottom: 4,
                      borderRadius: 10, alignItems: 'center',
                      backgroundColor: isTo ? '#059669' : '#f3f4f6',
                      borderWidth: isTo ? 0 : 1,
                      borderColor: '#e5e7eb',
                    }]}
                  >
                    <Text style={{ fontSize: 13, fontWeight: isTo ? '700' : '500', color: isTo ? '#fff' : '#374151' }}>{to12h(t)}</Text>
                  </TouchableOpacity>
                );
              })}
            </View>
          </View>

          {/* DUMMY PLACEHOLDER to keep old grid code from rendering — replaced above */}
          <View style={{ display: 'none' }}>
          <View style={{ position: 'relative', marginLeft: 48, marginRight: 16 }}>
            {/* Hour lines */}
            {GRID_HOURS.map(h => (
              <View key={h} style={{ position: 'absolute', left: -48, right: 0, top: (h - GRID_START) * HOUR_HEIGHT, height: HOUR_HEIGHT, flexDirection: 'row', alignItems: 'flex-start' }}>
                <Text style={{ width: 42, fontSize: 11, color: '#9ca3af', textAlign: 'right', paddingRight: 8, paddingTop: 2 }}>
                  {String(h).padStart(2, '0')}:00
                </Text>
                <View style={{ flex: 1, height: 1, backgroundColor: '#f3f4f6', marginTop: 8 }} />
              </View>
            ))}

            {/* Tappable time slots */}
            <View style={{ height: (GRID_END - GRID_START) * HOUR_HEIGHT }}>
              {CAL_TIMES.map((t, idx) => {
                const topPos = idx * (HOUR_HEIGHT / 2);
                const isSelected = booking.timeFrom === t;
                return (
                  <TouchableOpacity
                    key={t}
                    onPress={() => selectTimeFrom(t)}
                    style={[{
                      position: 'absolute', left: 0, right: 0,
                      top: topPos, height: HOUR_HEIGHT / 2,
                      justifyContent: 'center', paddingLeft: 8,
                      borderRadius: isSelected ? 8 : 0,
                      backgroundColor: isSelected ? '#2563eb' : 'transparent',
                      zIndex: isSelected ? 2 : 1,
                    }]}
                  >
                    {isSelected && (
                      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
                        <Ionicons name="time" size={14} color="#fff" />
                        <Text style={{ color: '#fff', fontWeight: '700', fontSize: 13 }}>{t}</Text>
                        <Text style={{ color: 'rgba(255,255,255,0.8)', fontSize: 12 }}>— selected</Text>
                      </View>
                    )}
                  </TouchableOpacity>
                );
              })}
            </View>
          </View>
          </View>{/* end display:none */}
        </ScrollView>

        {/* Bottom bar */}
        <View style={[s.bottomBar, { paddingTop: 8 }]}>
          {/* Any day/time checkbox */}
          <TouchableOpacity
            onPress={() => {
              setAnyDayTime(v => !v);
              if (!anyDayTime) {
                // Clear specific selections when enabling "any"
                setBooking(b => ({ ...b, dates: [], date: '', timeFrom: '', timeTo: '', time: '' }));
              }
            }}
            style={{ flexDirection: 'row', alignItems: 'center', gap: 10, marginBottom: 10, paddingHorizontal: 4 }}
          >
            <View style={{
              width: 22, height: 22, borderRadius: 6, borderWidth: 2,
              borderColor: anyDayTime ? '#2563eb' : '#d1d5db',
              backgroundColor: anyDayTime ? '#2563eb' : '#fff',
              alignItems: 'center', justifyContent: 'center'
            }}>
              {anyDayTime && <Ionicons name="checkmark" size={14} color="#fff" />}
            </View>
            <Text style={{ fontSize: 14, color: anyDayTime ? '#2563eb' : '#374151', fontWeight: anyDayTime ? '700' : '500' }}>
              Any day and time works
            </Text>
          </TouchableOpacity>

          {!anyDayTime && booking.dates.length > 0 && booking.timeFrom && (
            <Text style={{ textAlign: 'center', fontSize: 13, color: '#6b7280', marginBottom: 8 }}>
              📅 {booking.dates.map(v => { const d = dates.find(x => x.value === v); return d ? `${d.dayName} ${d.label}` : v; }).join(', ')}
              {'  '}⏰ {to12h(booking.timeFrom)}{booking.timeTo ? `–${to12h(booking.timeTo)}` : ''}
            </Text>
          )}
          {anyDayTime && (
            <Text style={{ textAlign: 'center', fontSize: 13, color: '#2563eb', marginBottom: 8, fontWeight: '600' }}>
              ✅ Any convenient time
            </Text>
          )}
          <TouchableOpacity
            style={[s.nextBtn, !canProceed && s.nextBtnDisabled]}
            disabled={!canProceed}
            onPress={() => {
              if (forcedProvider) {
                setBooking(b => ({ ...b, selectedTasker: forcedProvider }));
                setStep('confirm');
              } else {
                loadTaskers();
                setStep('taskers');
              }
            }}
            data-testid="datetime-continue-btn"
          >
            <Text style={s.nextBtnText}>{forcedProvider ? 'Review booking' : 'Find pros'}</Text>
            <Ionicons name="arrow-forward" size={20} color="#fff" />
          </TouchableOpacity>
        </View>
      </View>
    );
  }

  // STEP: TASKERS LIST
  if (step === 'taskers') {
    return (
      <View style={s.container}>
        <View style={s.stepHeader}>
          <TouchableOpacity onPress={goBack} style={s.backBtn}>
            <Ionicons name="arrow-back" size={24} color="#111827" />
          </TouchableOpacity>
          <Text style={s.stepTitle}>Pros</Text>
          <View style={{ width: 40 }} />
        </View>

        {/* Summary bar */}
        <View style={s.summaryBar}>
          <Ionicons name="location-outline" size={16} color="#6b7280" />
          <Text style={s.summaryText}>{booking.city} · {booking.date} · {to12h(booking.time)}</Text>
        </View>

        {loadingTaskers ? (
          <View style={s.centered}>
            <ActivityIndicator size="large" color="#2563eb" />
            <Text style={{ marginTop: 12, color: '#6b7280' }}>Searching for pros near you...</Text>
          </View>
        ) : taskers.length === 0 ? (
          <View style={s.centered}>
            <Ionicons name="calendar-outline" size={64} color="#d1d5db" />
            {otherDatesTaskers.length > 0 ? (
              <>
                <Text style={s.emptyTitle}>No pros available for your date</Text>
                <Text style={s.emptyText}>
                  {otherDatesTaskers.length} {otherDatesTaskers.length === 1 ? 'pro is' : 'pros are'} available in your area on other dates.
                </Text>
                <TouchableOpacity style={s.retryBtn} onPress={viewOtherDates} data-testid="view-other-dates-btn">
                  <Text style={s.retryBtnText}>View pros on other dates</Text>
                </TouchableOpacity>
                <TouchableOpacity style={s.retryBtnGhost} onPress={() => setStep('datetime')} data-testid="change-date-btn">
                  <Text style={s.retryBtnGhostText}>Change date &amp; time</Text>
                </TouchableOpacity>
              </>
            ) : (
              <>
                <Text style={s.emptyTitle}>No pros available yet</Text>
                <Text style={s.emptyText}>
                  There are currently no available pros for your request{booking.categoryName ? ` (${booking.categoryName})` : ''} in {booking.city || 'your area'}. As soon as a pro joins your area, we'll notify you.
                </Text>
                <View style={s.notifyBadge} data-testid="waitlist-notify-badge">
                  <Ionicons name="notifications-outline" size={16} color="#059669" />
                  <Text style={s.notifyBadgeText}>You're on the notify list for this request</Text>
                </View>
                <TouchableOpacity style={s.retryBtn} onPress={() => setStep('address')} data-testid="change-address-btn">
                  <Text style={s.retryBtnText}>Change address</Text>
                </TouchableOpacity>
              </>
            )}
          </View>
        ) : (
          <ScrollView contentContainerStyle={{ padding: 16, paddingBottom: 32 }}>
            {showingOtherDates ? (
              <View style={s.otherDatesBanner} data-testid="other-dates-banner">
                <Ionicons name="information-circle" size={18} color="#b45309" />
                <Text style={s.otherDatesBannerText}>
                  These pros aren't free on your selected date — pick one and adjust the date, or{' '}
                  <Text style={{ fontWeight: '800', textDecorationLine: 'underline' }} onPress={() => setStep('datetime')}>change your date</Text>.
                </Text>
              </View>
            ) : null}
            <Text style={s.taskerCount}>{taskers.length} pros in {booking.city}</Text>
            {taskers.map((tasker, idx) => {
              const profile = tasker.profile || {};
              // Use final_hourly_rate (includes commission) if available, otherwise apply 15% commission
              const baseRate = profile.hourly_rate || tasker.hourly_rate || 25;
              const rate = tasker.final_hourly_rate
                ? Math.round(tasker.final_hourly_rate)
                : Math.round(baseRate * 1.15);
              const rating = tasker.average_rating || tasker.rating || 0;
              const reviews = tasker.total_reviews || tasker.review_count || 0;
              const displayName = tasker.name || tasker.full_name || tasker.username || 'Pro';
              const skills = Array.isArray(profile.skills) ? profile.skills : [];
              const minHours = Math.max(1, Number(tasker.minimum_hours || profile.minimum_hours || 1));
              const availDays = getProviderAvailableDays(tasker.availability_slots);
              return (
              <TouchableOpacity
                key={tasker.user_id || idx}
                style={s.taskerCard}
                data-testid={`tasker-card-${idx}`}
                onPress={() => {
                  if (showingOtherDates) {
                    // "Other dates" flow: lock the calendar to this pro's working
                    // days and send the client back to pick a date that fits.
                    setForcedProvider(tasker);
                    setProviderAvailableDays(availDays);
                    setBooking(b => ({ ...b, selectedTasker: tasker }));
                    if (availDays.length > 0) {
                      const idx2 = dates.findIndex(d => availDays.includes(new Date(d.value + 'T00:00:00').getDay()));
                      if (idx2 >= 0) setCalDayIdx(idx2);
                    }
                    setStep('datetime');
                  } else {
                    setBooking(b => ({ ...b, selectedTasker: tasker }));
                    setStep('tasker_profile');
                  }
                }}
              >
                <View style={s.taskerCardLeft}>
                  {tasker.picture && !tasker.picture.includes('base64') ? (
                    <Image source={{ uri: tasker.picture }} style={s.taskerAvatar} />
                  ) : (
                    <View style={[s.taskerAvatar, { backgroundColor: '#2563eb', alignItems: 'center', justifyContent: 'center' }]}>
                      <Text style={{ fontSize: 20, color: '#fff', fontWeight: '700' }}>{displayName[0]?.toUpperCase()}</Text>
                    </View>
                  )}
                  {profile.badges?.includes('elite') && (
                    <View style={s.eliteBadge}>
                      <Text style={s.eliteBadgeText}>ELITE</Text>
                    </View>
                  )}
                  {tasker.ranking_position && tasker.ranking_position <= 3 && !tasker.is_new_boost ? (
                    <View style={s.rankBadge} data-testid={`tasker-rank-${idx}`}>
                      <Text style={s.rankBadgeText}>#{tasker.ranking_position}</Text>
                    </View>
                  ) : null}
                </View>
                <View style={{ flex: 1, marginLeft: 12 }}>
                  <Text style={s.taskerName}>{displayName}</Text>
                  <View style={s.ratingRow}>
                    <Ionicons name="star" size={14} color="#f59e0b" />
                    <Text style={s.ratingText}>{rating > 0 ? rating.toFixed(1) : 'New'}</Text>
                    <Text style={s.reviewCount}>({reviews} reviews)</Text>
                  </View>
                  <Text style={s.taskerSkills} numberOfLines={1}>
                    {skills.slice(0, 3).map((sk: any) => typeof sk === 'string' ? sk : sk?.name).filter(Boolean).join(' · ') || 'Pro'}
                  </Text>
                  <Text style={s.taskerMinHint}>Min {minHours} hr{minHours > 1 ? 's' : ''} · ≈ ${(rate * minHours).toFixed(0)}</Text>
                  {tasker.category_hours > 0 ? (
                    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 4, marginTop: 3 }} data-testid={`tasker-exp-${idx}`}>
                      <Ionicons name="time-outline" size={12} color="#2563eb" />
                      <Text style={s.taskerExp}>{Math.round(tasker.category_hours)} hrs experience in {booking.categoryName || 'this service'}</Text>
                    </View>
                  ) : tasker.is_new_boost ? (
                    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 4, marginTop: 3 }} data-testid={`tasker-newpro-${idx}`}>
                      <Ionicons name="sparkles-outline" size={12} color="#059669" />
                      <Text style={[s.taskerExp, { color: '#059669' }]}>New pro — be their first client!</Text>
                    </View>
                  ) : null}
                  {showingOtherDates && availDays.length > 0 ? (
                    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 4, marginTop: 4 }} data-testid={`tasker-avail-days-${idx}`}>
                      <Ionicons name="calendar-outline" size={12} color="#059669" />
                      <Text style={{ fontSize: 11, color: '#059669', fontWeight: '700' }}>
                        Available: {availDays.map(d => WEEKDAY_LABELS[d]).join(', ')}
                      </Text>
                    </View>
                  ) : null}
                  {!showingOtherDates ? (() => {
                    const days7 = getNext7Availability(tasker.availability_slots);
                    const anyAvail = days7.some(d => d.available);
                    return anyAvail ? (
                      <View style={s.availStrip} data-testid={`tasker-avail7-${idx}`}>
                        {days7.map((d, i) => (
                          <View key={i} style={[s.availDay, d.available ? s.availDayOn : s.availDayOff]}>
                            <Text style={[s.availDow, d.available ? s.availDowOn : null]}>{d.dow}</Text>
                            <Text style={[s.availNum, d.available ? s.availNumOn : null]}>{d.num}</Text>
                          </View>
                        ))}
                      </View>
                    ) : (
                      <Text style={s.notAvailText} data-testid={`tasker-notavail-${idx}`}>Not available</Text>
                    );
                  })() : null}
                </View>
                <View style={s.taskerCardRight}>
                  <Text style={s.taskerRate}>${rate}</Text>
                  <Text style={s.taskerRateLabel}>/hr</Text>
                  <Ionicons name="chevron-forward" size={18} color="#9ca3af" style={{ marginTop: 4 }} />
                </View>
              </TouchableOpacity>
              );
            })}
          </ScrollView>
        )}
      </View>
    );
  }

  // STEP: TASKER PROFILE
  if (step === 'tasker_profile' && booking.selectedTasker) {
    const tasker = booking.selectedTasker;
    const tProfile = tasker.profile || {};
    const tBaseRate = tProfile.hourly_rate || tasker.hourly_rate || 25;
    const tRate = tasker.final_hourly_rate
      ? Math.round(tasker.final_hourly_rate)
      : Math.round(tBaseRate * 1.15);
    const tRating = tasker.average_rating || tasker.rating || 0;
    const tReviews = tasker.total_reviews || tasker.review_count || 0;
    const tName = tasker.name || tasker.full_name || tasker.username || 'Pro';
    const tSkills = Array.isArray(tProfile.skills) ? tProfile.skills : [];
    const tPhotos = Array.isArray(tProfile.portfolio_photos) ? tProfile.portfolio_photos : [];
    // Work photos for the exact category the client is booking (option a).
    const searchedCatId = String(booking.categoryId || '').toLowerCase();
    const catPhotos: { uri: string; caption?: string }[] = [];
    tSkills.forEach((sk: any) => {
      if (sk && typeof sk === 'object' && String(sk.category_id || '').toLowerCase() === searchedCatId) {
        (Array.isArray(sk.photos) ? sk.photos : []).forEach((p: any) => {
          if (p && p.uri) catPhotos.push({ uri: p.uri, caption: p.caption });
        });
      }
    });
    const tMinHours = Math.max(1, Number(tasker.minimum_hours || tProfile.minimum_hours || 1));
    return (
      <View style={s.container}>
        <View style={s.stepHeader}>
          <TouchableOpacity onPress={goBack} style={s.backBtn}>
            <Ionicons name="arrow-back" size={24} color="#111827" />
          </TouchableOpacity>
          <Text style={s.stepTitle}>Pro profile</Text>
          <View style={{ width: 40 }} />
        </View>
        <ScrollView contentContainerStyle={{ paddingBottom: 100 }}>
          {/* Hero */}
          <View style={s.taskerHero}>
            {tasker.picture && !tasker.picture.includes('base64') ? (
              <Image source={{ uri: tasker.picture }} style={s.taskerHeroAvatar} />
            ) : (
              <View style={[s.taskerHeroAvatar, { backgroundColor: '#2563eb', alignItems: 'center', justifyContent: 'center' }]}>
                <Text style={{ fontSize: 40, color: '#fff', fontWeight: '700' }}>{tName[0]?.toUpperCase()}</Text>
              </View>
            )}
            <Text style={s.taskerHeroName}>{tName}</Text>
            <View style={s.ratingRow}>
              {[1,2,3,4,5].map(i => (
                <Ionicons key={i} name={i <= Math.round(tRating || 5) ? 'star' : 'star-outline'} size={18} color="#f59e0b" />
              ))}
              <Text style={[s.ratingText, { marginLeft: 6 }]}>{tRating > 0 ? tRating.toFixed(1) : 'New'} · {tReviews} reviews</Text>
            </View>
            <Text style={s.taskerHeroRate}>${tRate}/hr</Text>
          </View>

          {/* Minimum charge notice */}
          <View style={s.minChargeNotice} data-testid="tasker-min-charge">
            <Ionicons name="time-outline" size={18} color="#b45309" />
            <Text style={s.minChargeNoticeText}>
              Minimum charge: {tMinHours} hour{tMinHours > 1 ? 's' : ''} (≈ ${(tRate * tMinHours).toFixed(0)}). You pay for at least {tMinHours} hour{tMinHours > 1 ? 's' : ''}; extra time is billed per minute.
            </Text>
          </View>

          {/* Task summary */}
          <View style={s.bookingSummaryCard}>
            <Text style={s.bookingSummaryTitle}>Order details</Text>
            <View style={s.bookingSummaryRow}>
              <Ionicons name="construct-outline" size={16} color="#6b7280" />
              <Text style={s.bookingSummaryText}>{booking.skillName}</Text>
            </View>
            <View style={s.bookingSummaryRow}>
              <Ionicons name="location-outline" size={16} color="#6b7280" />
              <Text style={s.bookingSummaryText}>{booking.unit ? `${booking.address}, ${booking.unit}` : booking.address}, {booking.city}, {booking.state}</Text>
            </View>
            <View style={s.bookingSummaryRow}>
              <Ionicons name="calendar-outline" size={16} color="#6b7280" />
              <Text style={s.bookingSummaryText}>{booking.date} at {to12h(booking.time)}</Text>
            </View>
          </View>

          {/* Bio */}
          {tProfile.bio ? (
            <View style={s.section}>
              <Text style={s.sectionTitle}>About the pro</Text>
              <Text style={s.bioText}>{tProfile.bio}</Text>
            </View>
          ) : null}

          {/* Work photos for the searched category (option a) — hidden when none */}
          {catPhotos.length > 0 ? (
            <View style={s.section} data-testid="tasker-category-photos">
              <Text style={s.sectionTitle}>{booking.categoryName || 'Work'} — this pro's work</Text>
              <ScrollView horizontal showsHorizontalScrollIndicator={false} style={{ marginTop: 8 }}>
                {catPhotos.map((ph, i) => (
                  <View key={i} style={{ marginRight: 10, width: 160 }}>
                    <Image source={{ uri: ph.uri }} style={s.catPhotoThumb} resizeMode="cover" />
                    {ph.caption ? <Text style={s.catPhotoCaption} numberOfLines={2}>{ph.caption}</Text> : null}
                  </View>
                ))}
              </ScrollView>
            </View>
          ) : null}

          {/* Skills — tap to expand description + work photos (option b) */}
          {tSkills.length > 0 ? (
            <View style={s.section}>
              <Text style={s.sectionTitle}>Skills</Text>
              <Text style={s.servicesHint}>Tap a skill to see the pro's experience and photos of completed work.</Text>
              {tSkills.slice(0, 12).map((sk: any, i: number) => {
                const skill: any = typeof sk === 'string' ? { name: sk } : (sk || {});
                const photos = (Array.isArray(skill.photos) ? skill.photos : []).filter((p: any) => p && p.uri);
                const isOpen = expandedTaskerSkill === i;
                return (
                  <View key={i} style={s.skillCard} data-testid={`tasker-skill-${i}`}>
                    <TouchableOpacity
                      style={s.skillCardHeader}
                      activeOpacity={0.7}
                      onPress={() => setExpandedTaskerSkill(isOpen ? null : i)}
                      data-testid={`tasker-skill-toggle-${i}`}
                    >
                      <Ionicons name="checkmark-circle" size={18} color="#10b981" />
                      <Text style={s.skillCardTitle}>{skill.name}</Text>
                      {skill.hourly_rate ? <Text style={s.skillCardRate}>${skill.hourly_rate}/hr</Text> : null}
                      <Ionicons name={isOpen ? 'chevron-up' : 'chevron-down'} size={18} color="#9ca3af" style={{ marginLeft: 8 }} />
                    </TouchableOpacity>
                    {isOpen ? (
                      <View style={s.skillExpanded}>
                        {skill.experience ? (
                          <Text style={s.skillCardExp}>{skill.experience}</Text>
                        ) : (
                          <Text style={s.skillEmptyText}>No description added yet for this service.</Text>
                        )}
                        {photos.length > 0 ? (
                          <ScrollView horizontal showsHorizontalScrollIndicator={false} style={{ marginTop: 10 }}>
                            {photos.map((ph: any, pi: number) => (
                              <View key={pi} style={{ marginRight: 10, width: 160 }}>
                                <Image source={{ uri: ph.uri }} style={s.catPhotoThumb} resizeMode="cover" />
                                {ph.caption ? <Text style={s.catPhotoCaption} numberOfLines={2}>{ph.caption}</Text> : null}
                              </View>
                            ))}
                          </ScrollView>
                        ) : (
                          <Text style={s.skillEmptyText}>No work photos yet.</Text>
                        )}
                      </View>
                    ) : null}
                  </View>
                );
              })}
            </View>
          ) : null}

          {/* General portfolio (kept, only when photos exist) */}
          {tPhotos.length > 0 ? (
            <View style={s.section}>
              <Text style={s.sectionTitle}>Work photos</Text>
              <ScrollView horizontal showsHorizontalScrollIndicator={false}>
                {tPhotos.map((photo: string, i: number) => (
                  <Image key={i} source={{ uri: photo }} style={s.portfolioThumb} />
                ))}
              </ScrollView>
            </View>
          ) : null}
        </ScrollView>

        {/* Book button */}
        <View style={s.bottomBar}>
          <TouchableOpacity style={s.nextBtn} onPress={() => setStep('confirm')}>
            <Text style={s.nextBtnText}>Book</Text>
            <Ionicons name="checkmark-circle" size={20} color="#fff" />
          </TouchableOpacity>
        </View>
      </View>
    );
  }

  // STEP: CONFIRM
  if (step === 'confirm') {
    // Loading overlay while auto-submitting a resumed booking after register
    if (resumingBooking) {
      return (
        <View style={[s.container, { justifyContent: 'center', alignItems: 'center', padding: 32 }]}>
          <View style={{ alignItems: 'center', gap: 16 }}>
            <ActivityIndicator size="large" color="#2563eb" />
            <Text style={{ fontSize: 18, fontWeight: '700', color: '#111827' }}>Finishing your booking…</Text>
            <Text style={{ fontSize: 14, color: '#6b7280', textAlign: 'center', maxWidth: 280 }}>
              Thanks for registering! We're handing the task to the pro.
            </Text>
          </View>
        </View>
      );
    }
    const tasker = booking.selectedTasker!;
    const cProfile = tasker.profile || {};
    const cBaseRate = cProfile.hourly_rate || tasker.hourly_rate || 25;
    const cRate = tasker.final_hourly_rate
      ? Math.round(tasker.final_hourly_rate)
      : Math.round(cBaseRate * 1.15);
    const cRating = tasker.average_rating || tasker.rating || 0;
    const cName = tasker.name || tasker.full_name || tasker.username || 'Pro';
    return (
      <View style={s.container}>
        <View style={s.stepHeader}>
          <TouchableOpacity onPress={goBack} style={s.backBtn}>
            <Ionicons name="arrow-back" size={24} color="#111827" />
          </TouchableOpacity>
          <Text style={s.stepTitle}>Confirmation</Text>
          <View style={{ width: 40 }} />
        </View>
        <ScrollView contentContainerStyle={{ padding: 20, paddingBottom: 120 }}>
          <View style={s.confirmCard}>
            <Text style={s.confirmTitle}>Order details</Text>
            {[
              { icon: 'construct-outline', label: 'Service', value: booking.skillName },
              { icon: 'document-text-outline', label: 'Description', value: booking.taskDescription },
              { icon: 'location-outline', label: 'Address', value: `${booking.address}, ${booking.city}` },
              {
                icon: 'calendar-outline',
                label: 'Date',
                value: anyDayTime
                  ? 'Any convenient day'
                  : booking.dates.length > 1
                    ? booking.dates.join(', ')
                    : booking.date || booking.dates[0] || 'not specified'
              },
              {
                icon: 'time-outline',
                label: 'Time',
                value: anyDayTime
                  ? 'Any convenient time'
                  : booking.timeFrom
                    ? (booking.timeTo ? `${to12h(booking.timeFrom)} – ${to12h(booking.timeTo)}` : to12h(booking.timeFrom))
                    : to12h(booking.time) || 'not specified'
              },
            ].map(row => (
              <View key={row.label} style={s.confirmRow}>
                <Ionicons name={row.icon as any} size={18} color="#6b7280" style={{ width: 24 }} />
                <View style={{ flex: 1 }}>
                  <Text style={s.confirmLabel}>{row.label}</Text>
                  <Text style={s.confirmValue}>{row.value}</Text>
                </View>
              </View>
            ))}
          </View>

          {/* Tasker card */}
          <View style={s.confirmTaskerCard}>
            {tasker.picture && !tasker.picture.includes('base64') ? (
              <Image source={{ uri: tasker.picture }} style={s.confirmTaskerAvatar} />
            ) : (
              <View style={[s.confirmTaskerAvatar, { backgroundColor: '#2563eb', alignItems: 'center', justifyContent: 'center' }]}>
                <Text style={{ fontSize: 22, color: '#fff', fontWeight: '700' }}>{cName[0]?.toUpperCase()}</Text>
              </View>
            )}
            <View style={{ flex: 1, marginLeft: 12 }}>
              <Text style={s.taskerName}>{cName}</Text>
              <View style={s.ratingRow}>
                <Ionicons name="star" size={14} color="#f59e0b" />
                <Text style={s.ratingText}>{cRating > 0 ? cRating.toFixed(1) : 'New'}</Text>
              </View>
            </View>
            <Text style={s.taskerRate}>${cRate}/hr</Text>
          </View>

          {/* Photos preview in confirm */}
          {booking.photos.length > 0 && (
            <View style={[s.confirmCard, { marginBottom: 16 }]}>
              <Text style={s.confirmTitle}>Task photos ({booking.photos.length})</Text>
              <ScrollView horizontal showsHorizontalScrollIndicator={false}>
                <View style={{ flexDirection: 'row', gap: 8 }}>
                  {booking.photos.map((photo, idx) => (
                    <Image
                      key={idx}
                      source={{ uri: `data:image/jpeg;base64,${photo}` }}
                      style={{ width: 80, height: 80, borderRadius: 10 }}
                    />
                  ))}
                </View>
              </ScrollView>
            </View>
          )}

          {!user ? (
            <View style={s.registerBanner}>
              <Ionicons name="information-circle" size={22} color="#1d4ed8" />
              <View style={{ flex: 1 }}>
                <Text style={s.registerBannerTitle}>Registration required</Text>
                <Text style={s.registerBannerText}>
                  To let a pro accept your task and contact you, create an account. It takes less than a minute — after registering we'll finish the booking automatically.
                </Text>
              </View>
            </View>
          ) : null}
        </ScrollView>

        <View style={s.bottomBar}>
          <TouchableOpacity style={s.nextBtn} onPress={submitBooking} disabled={booking_submitting}>
            {booking_submitting ? <ActivityIndicator color="#fff" /> : (
              <>
                <Text style={s.nextBtnText}>
                  {user ? 'Confirm booking' : 'Register and finish'}
                </Text>
                <Ionicons name={user ? 'checkmark-circle' : 'log-in'} size={20} color="#fff" />
              </>
            )}
          </TouchableOpacity>
        </View>
      </View>
    );
  }

  // ── SUCCESS STEP ──────────────────────────────────────────────────────────
  if (step === 'success') {
    const tasker = booking.selectedTasker;
    const taskerName = tasker ? `${tasker.first_name || ''} ${tasker.last_name || ''}`.trim() : '';
    return (
      <View style={[s.container, { justifyContent: 'center', alignItems: 'center', padding: 32 }]}>
        <View style={{ alignItems: 'center', gap: 20 }}>
          <View style={{ width: 96, height: 96, borderRadius: 48, backgroundColor: '#d1fae5', alignItems: 'center', justifyContent: 'center' }}>
            <Ionicons name="checkmark-circle" size={56} color="#10b981" />
          </View>
          <Text style={{ fontSize: 26, fontWeight: '800', color: '#111827', textAlign: 'center' }}>Booking confirmed!</Text>
          <Text style={{ fontSize: 15, color: '#6b7280', textAlign: 'center', lineHeight: 22 }}>
            {taskerName ? `Pro ${taskerName} received your order.` : 'Your order has been accepted.'}{`\n`}Please wait for the pro to confirm.
          </Text>
          <View style={{ width: '100%', backgroundColor: '#fff', borderRadius: 16, padding: 20, gap: 10, borderWidth: 1, borderColor: '#e5e7eb' }}>
            <Text style={{ fontWeight: '700', fontSize: 15, color: '#111827' }}>Order details</Text>
            <Text style={{ color: '#6b7280' }}>📋 {booking.skillName || booking.categoryName}</Text>
            {booking.address ? <Text style={{ color: '#6b7280' }}>📍 {booking.address}, {booking.city}</Text> : null}
            {booking.date || (booking.dates.length > 0) ? <Text style={{ color: '#6b7280' }}>📅 {booking.dates.length > 0 ? booking.dates[0] : booking.date} at {to12h(booking.timeFrom || booking.time)}</Text> : null}
          </View>
          <TouchableOpacity
            style={[s.nextBtn, { width: '100%', marginTop: 8 }]}
            onPress={() => {
              setStep('home');
              setBooking({ categoryId: '', categoryName: '', skillName: '', taskDescription: '', address: '', city: '', dates: [], date: '', timeFrom: '', timeTo: '', time: '', selectedTasker: null, photos: [] });
              router.replace('/(tabs)/bookings');
            }}
          >
            <Text style={s.nextBtnText}>View my orders</Text>
            <Ionicons name="arrow-forward" size={18} color="#fff" />
          </TouchableOpacity>
          <TouchableOpacity
            style={{ paddingVertical: 12 }}
            onPress={() => {
              setStep('home');
              setBooking({ categoryId: '', categoryName: '', skillName: '', taskDescription: '', address: '', city: '', dates: [], date: '', timeFrom: '', timeTo: '', time: '', selectedTasker: null, photos: [] });
            }}
          >
            <Text style={{ color: '#6b7280', fontSize: 14 }}>Back to home</Text>
          </TouchableOpacity>
        </View>
      </View>
    );
  }

  if (step === 'out_of_area') {
    const msg = serviceArea?.message || "Ono-Fix isn't available in your area just yet — but we're expanding fast and will be there soon!";
    return (
      <View style={[s.container, { justifyContent: 'center', alignItems: 'center', padding: 32 }]}>
        <View style={{ alignItems: 'center', gap: 20 }}>
          <View style={{ width: 96, height: 96, borderRadius: 48, backgroundColor: '#fef3c7', alignItems: 'center', justifyContent: 'center' }}>
            <Ionicons name="location-outline" size={54} color="#f59e0b" />
          </View>
          <Text style={{ fontSize: 24, fontWeight: '800', color: '#111827', textAlign: 'center' }}>Coming soon to your area</Text>
          <Text style={{ fontSize: 15, color: '#6b7280', textAlign: 'center', lineHeight: 22 }}>{msg}</Text>
          <View style={{ width: '100%', backgroundColor: '#ecfdf5', borderRadius: 16, padding: 16, borderWidth: 1, borderColor: '#a7f3d0' }}>
            <Text style={{ color: '#047857', textAlign: 'center', fontSize: 14, lineHeight: 20, fontWeight: '600' }}>
              We've saved your details{user?.email ? ` (${user.email})` : ''} and we'll notify you as soon as Ono-Fix launches in {booking.city || 'your area'}. Thank you for your interest — you'll be among the first to know!
            </Text>
          </View>
          <TouchableOpacity
            style={[s.nextBtn, { width: '100%', marginTop: 8 }]}
            onPress={() => {
              setStep('home');
              setBooking({ categoryId: '', categoryName: '', skillName: '', taskDescription: '', address: '', city: '', dates: [], date: '', timeFrom: '', timeTo: '', time: '', selectedTasker: null, photos: [] });
            }}
            data-testid="out-of-area-home-btn"
          >
            <Text style={s.nextBtnText}>Back to home</Text>
            <Ionicons name="arrow-forward" size={18} color="#fff" />
          </TouchableOpacity>
        </View>
      </View>
    );
  }

  return null;
}

// ─── STYLES ───────────────────────────────────────────────────────────────────
const s = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#f9fafb' },
  centered: { flex: 1, alignItems: 'center', justifyContent: 'center', padding: 32 },
  header: { backgroundColor: '#fff', paddingHorizontal: 20, paddingTop: 56, paddingBottom: 16, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', borderBottomWidth: 1, borderBottomColor: '#f3f4f6' },
  greeting: { fontSize: 22, fontWeight: '700', color: '#111827' },
  headerSub: { fontSize: 14, color: '#6b7280', marginTop: 2 },
  headerAvatar: { width: 40, height: 40, borderRadius: 20 },
  searchBox: { flexDirection: 'row', alignItems: 'center', backgroundColor: '#fff', marginHorizontal: 16, marginTop: 6, marginBottom: 10, paddingHorizontal: 12, paddingVertical: 7, borderRadius: 12, borderWidth: 1, borderColor: '#e5e7eb', gap: 8 },
  searchInput: { flex: 1, fontSize: 14, color: '#111827' },
  searchCamBtn: { backgroundColor: '#2563eb', width: 34, height: 34, borderRadius: 10, alignItems: 'center', justifyContent: 'center' },
  photoCta: { flexDirection: 'row', alignItems: 'center', gap: 8, alignSelf: 'flex-start', marginHorizontal: 16, marginTop: -6, marginBottom: 6, paddingHorizontal: 14, paddingVertical: 9, backgroundColor: '#eff6ff', borderRadius: 12, borderWidth: 1, borderColor: '#bfdbfe' },
  photoCtaText: { color: '#1d4ed8', fontWeight: '700', fontSize: 13.5 },
  photoCtaBadge: { backgroundColor: '#2563eb', borderRadius: 6, paddingHorizontal: 6, paddingVertical: 2 },
  photoCtaBadgeText: { color: '#fff', fontSize: 10, fontWeight: '800' },
  photoResultImg: { width: '100%', height: 200, borderRadius: 16, marginBottom: 16, backgroundColor: '#e5e7eb' },
  photoStripImg: { width: 96, height: 96, borderRadius: 12, backgroundColor: '#e5e7eb' },
  aiBlock: { marginHorizontal: 16, marginTop: 10, marginBottom: 6, backgroundColor: '#fff', borderRadius: 16, padding: 12, borderWidth: 1, borderColor: '#e5e7eb', shadowColor: '#1e3a8a', shadowOpacity: 0.06, shadowRadius: 12, shadowOffset: { width: 0, height: 4 }, elevation: 2 },
  aiBlockTitle: { fontSize: 16, fontWeight: '800', color: '#111827', marginBottom: 2 },
  aiBlockSub: { fontSize: 12, color: '#6b7280', marginBottom: 8 },
  aiTitleRow: { flexDirection: 'row', alignItems: 'flex-start', justifyContent: 'space-between' },
  installBtn: { flexDirection: 'row', alignItems: 'center', gap: 4, backgroundColor: '#eff6ff', borderWidth: 1, borderColor: '#bfdbfe', borderRadius: 999, paddingHorizontal: 10, paddingVertical: 5, marginBottom: 8 },
  installBtnText: { color: '#2563eb', fontWeight: '700', fontSize: 12 },
  aiSteps: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', marginBottom: 10 },
  aiStep: { alignItems: 'center', flex: 1 },
  aiStepIcon: { width: 32, height: 32, borderRadius: 10, alignItems: 'center', justifyContent: 'center', marginBottom: 4 },
  aiStepText: { fontSize: 10, color: '#374151', fontWeight: '600', textAlign: 'center' },
  aiTray: { marginBottom: 10 },
  aiThumbWrap: { position: 'relative' },
  aiThumb: { width: 56, height: 56, borderRadius: 10, backgroundColor: '#e5e7eb' },
  aiThumbX: { position: 'absolute', top: -6, right: -6, backgroundColor: '#ef4444', width: 20, height: 20, borderRadius: 10, alignItems: 'center', justifyContent: 'center' },
  aiThumbAdd: { width: 56, height: 56, borderRadius: 10, borderWidth: 1.5, borderColor: '#bfdbfe', borderStyle: 'dashed', alignItems: 'center', justifyContent: 'center', backgroundColor: '#eff6ff' },
  aiBtnRow: { flexDirection: 'row', gap: 10 },
  aiPrimaryBtn: { flex: 1, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 8, backgroundColor: '#2563eb', borderRadius: 12, paddingVertical: 10 },
  aiPrimaryBtnText: { color: '#fff', fontWeight: '700', fontSize: 14 },
  aiGhostBtn: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 6, backgroundColor: '#eff6ff', borderRadius: 12, paddingVertical: 10, paddingHorizontal: 16, borderWidth: 1, borderColor: '#bfdbfe' },
  aiGhostBtnText: { color: '#2563eb', fontWeight: '700', fontSize: 13 },
  aiAnalyzeBtn: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 8, backgroundColor: '#7c3aed', borderRadius: 12, paddingVertical: 11, marginTop: 8 },
  aiAnalyzeBtnText: { color: '#fff', fontWeight: '700', fontSize: 14 },
  aiHint: { fontSize: 10, color: '#9ca3af', textAlign: 'center', marginTop: 6 },
  candCard: { flexDirection: 'row', alignItems: 'flex-start', gap: 12, backgroundColor: '#fff', borderRadius: 14, padding: 14, borderWidth: 1.5, borderColor: '#e5e7eb', marginBottom: 10 },
  candCardActive: { borderColor: '#2563eb', backgroundColor: '#eff6ff' },
  candRadio: { width: 22, height: 22, borderRadius: 11, borderWidth: 2, borderColor: '#cbd5e1', alignItems: 'center', justifyContent: 'center', marginTop: 2 },
  candRadioActive: { backgroundColor: '#2563eb', borderColor: '#2563eb' },
  candSkill: { fontSize: 15, fontWeight: '800', color: '#111827', flex: 1 },
  candCat: { fontSize: 12, color: '#6b7280', marginTop: 2 },
  candSummary: { fontSize: 13, color: '#374151', marginTop: 6, lineHeight: 18 },
  candMeta: { fontSize: 12, color: '#2563eb', fontWeight: '700', marginTop: 8 },

  detectCard: { backgroundColor: '#fff', borderRadius: 16, padding: 16, borderWidth: 1, borderColor: '#e5e7eb' },
  detectSkill: { fontSize: 20, fontWeight: '800', color: '#111827', flex: 1 },
  confBadge: { backgroundColor: '#dcfce7', borderRadius: 8, paddingHorizontal: 8, paddingVertical: 4 },
  confBadgeText: { color: '#15803d', fontSize: 12, fontWeight: '700' },
  detectCat: { fontSize: 13, color: '#2563eb', fontWeight: '600', marginTop: 4 },
  detectSummary: { fontSize: 14, color: '#374151', lineHeight: 20, marginTop: 10 },
  estRow: { flexDirection: 'row', gap: 12, marginTop: 14 },
  catEditWrap: { marginTop: 4, marginBottom: 4 },
  catEditLabel: { fontSize: 12, fontWeight: '700', color: '#6b7280', marginBottom: 6, textTransform: 'uppercase', letterSpacing: 0.5 },
  catEditBtn: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', backgroundColor: '#fff', borderRadius: 12, paddingHorizontal: 14, paddingVertical: 12, borderWidth: 1.5, borderColor: '#dbeafe' },
  catEditValue: { fontSize: 15, fontWeight: '700', color: '#111827' },
  catPicker: { marginTop: 8, backgroundColor: '#fff', borderRadius: 12, borderWidth: 1, borderColor: '#e5e7eb', padding: 6 },
  catPickerHint: { fontSize: 12, color: '#6b7280', paddingHorizontal: 8, paddingVertical: 6 },
  catPickerItem: { flexDirection: 'row', alignItems: 'center', gap: 10, paddingHorizontal: 10, paddingVertical: 11, borderRadius: 10 },
  catPickerItemActive: { backgroundColor: '#f5f3ff' },
  catPickerText: { fontSize: 14, color: '#374151' },
  estTile: { flex: 1, backgroundColor: '#fff', borderRadius: 14, padding: 14, borderWidth: 1, borderColor: '#e5e7eb', alignItems: 'flex-start', gap: 6 },
  estLabel: { fontSize: 12, color: '#6b7280' },
  estValue: { fontSize: 18, fontWeight: '800', color: '#111827' },
  estNote: { fontSize: 12, color: '#9ca3af', marginTop: 8 },
  proMini: { flexDirection: 'row', alignItems: 'center', backgroundColor: '#fff', borderRadius: 14, padding: 12, borderWidth: 1, borderColor: '#e5e7eb', marginBottom: 10 },
  proEmpty: { flexDirection: 'row', alignItems: 'center', gap: 10, backgroundColor: '#f3f4f6', borderRadius: 12, padding: 14, marginTop: 4 },
  proEmptyText: { flex: 1, fontSize: 13, color: '#6b7280', lineHeight: 18 },
  secondaryBtn: { marginTop: 10, alignItems: 'center', paddingVertical: 12 },
  secondaryBtnText: { color: '#2563eb', fontSize: 14, fontWeight: '700' },
  sectionTitle: { fontSize: 17, fontWeight: '700', color: '#111827', marginBottom: 12 },
  grid: { flexDirection: 'row', flexWrap: 'wrap', gap: 12 },
  catCard: { width: '47%', aspectRatio: 1, borderRadius: 16, padding: 16, justifyContent: 'space-between', gap: 8, borderWidth: 1, borderColor: 'rgba(0,0,0,0.04)' },
  catIcon: { width: 56, height: 56, borderRadius: 16, alignItems: 'center', justifyContent: 'center' },
  catName: { fontSize: 15, fontWeight: '700', lineHeight: 18 },
  catCount: { fontSize: 12, color: '#6b7280', fontWeight: '500' },
  popularRow: { flexDirection: 'row', alignItems: 'center', backgroundColor: '#fff', borderRadius: 14, padding: 14, marginBottom: 10, borderWidth: 1, borderColor: '#f3f4f6', gap: 12 },
  popularEmoji: { fontSize: 24 },
  popularName: { fontSize: 15, fontWeight: '600', color: '#111827' },
  popularCat: { fontSize: 12, color: '#6b7280', marginTop: 2 },
  stepHeader: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingHorizontal: 16, paddingTop: 52, paddingBottom: 16, backgroundColor: '#fff', borderBottomWidth: 1, borderBottomColor: '#f3f4f6' },
  stepTitle: { fontSize: 18, fontWeight: '700', color: '#111827' },
  stepSubtitle: { fontSize: 16, color: '#374151', marginBottom: 20 },
  backBtn: { width: 40, height: 40, alignItems: 'center', justifyContent: 'center' },
  skillRow: { flexDirection: 'row', alignItems: 'center', backgroundColor: '#fff', borderRadius: 14, padding: 16, marginBottom: 10, borderWidth: 1, borderColor: '#f3f4f6', gap: 12 },
  skillDot: { width: 10, height: 10, borderRadius: 5 },
  skillRowText: { flex: 1, fontSize: 16, color: '#111827' },
  selectedSkillBadge: { flexDirection: 'row', alignItems: 'center', backgroundColor: '#eff6ff', borderRadius: 10, paddingHorizontal: 12, paddingVertical: 8, marginBottom: 20, gap: 8, alignSelf: 'flex-start' },
  selectedSkillText: { fontSize: 14, color: '#2563eb', fontWeight: '600' },
  fieldLabel: { fontSize: 14, fontWeight: '600', color: '#374151', marginBottom: 8, marginTop: 4 },
  selectField: { flexDirection: 'row', alignItems: 'center', gap: 10, backgroundColor: '#fff', borderRadius: 12, borderWidth: 1, borderColor: '#e5e7eb', paddingHorizontal: 14, paddingVertical: 13, marginBottom: 16 },
  selectFieldText: { flex: 1, fontSize: 15, color: '#111827' },
  modalOverlay: { flex: 1, backgroundColor: 'rgba(0,0,0,0.4)', justifyContent: 'flex-end' },
  stateSheet: { backgroundColor: '#fff', borderTopLeftRadius: 20, borderTopRightRadius: 20, paddingBottom: 24 },
  stateSheetHeader: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', padding: 18, borderBottomWidth: 1, borderBottomColor: '#f3f4f6' },
  stateSheetTitle: { fontSize: 17, fontWeight: '700', color: '#111827' },
  stateRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingHorizontal: 20, paddingVertical: 14, borderBottomWidth: 1, borderBottomColor: '#f9fafb' },
  stateRowText: { fontSize: 15, color: '#374151' },
  input: { backgroundColor: '#fff', borderRadius: 12, borderWidth: 1, borderColor: '#e5e7eb', paddingHorizontal: 14, paddingVertical: 12, fontSize: 15, color: '#111827', marginBottom: 16 },
  textArea: { backgroundColor: '#fff', borderRadius: 12, borderWidth: 1, borderColor: '#e5e7eb', paddingHorizontal: 14, paddingVertical: 12, fontSize: 15, color: '#111827', minHeight: 120, marginBottom: 8 },
  hint: { fontSize: 13, color: '#9ca3af', marginBottom: 20 },
  chipsRow: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginBottom: 16 },
  chip: { paddingHorizontal: 14, paddingVertical: 8, borderRadius: 20, backgroundColor: '#f3f4f6', borderWidth: 1, borderColor: '#e5e7eb' },
  chipActive: { backgroundColor: '#eff6ff', borderColor: '#2563eb' },
  chipText: { fontSize: 14, color: '#374151' },
  chipTextActive: { color: '#2563eb', fontWeight: '600' },
  dateChip: { alignItems: 'center', paddingHorizontal: 14, paddingVertical: 10, borderRadius: 12, backgroundColor: '#fff', borderWidth: 1, borderColor: '#e5e7eb', marginRight: 8, minWidth: 64 },
  dateChipActive: { backgroundColor: '#2563eb', borderColor: '#2563eb' },
  dateDayName: { fontSize: 12, color: '#6b7280', marginBottom: 2 },
  dateLabel: { fontSize: 14, fontWeight: '600', color: '#111827' },
  timesGrid: { flexDirection: 'row', flexWrap: 'wrap', gap: 10 },
  timeChip: { paddingHorizontal: 16, paddingVertical: 10, borderRadius: 10, backgroundColor: '#fff', borderWidth: 1, borderColor: '#e5e7eb' },
  timeChipActive: { backgroundColor: '#2563eb', borderColor: '#2563eb' },
  timeChipText: { fontSize: 14, color: '#374151' },
  timeChipTextActive: { color: '#fff', fontWeight: '600' },
  bottomBar: { position: 'absolute', bottom: 0, left: 0, right: 0, padding: 16, backgroundColor: '#fff', borderTopWidth: 1, borderTopColor: '#f3f4f6' },
  nextBtn: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', backgroundColor: '#2563eb', borderRadius: 14, paddingVertical: 16, gap: 8 },
  nextBtnDisabled: { backgroundColor: '#93c5fd' },
  nextBtnText: { color: '#fff', fontSize: 16, fontWeight: '700' },
  summaryBar: { flexDirection: 'row', alignItems: 'center', backgroundColor: '#fff', paddingHorizontal: 16, paddingVertical: 10, borderBottomWidth: 1, borderBottomColor: '#f3f4f6', gap: 6 },
  summaryText: { fontSize: 13, color: '#6b7280' },
  taskerCount: { fontSize: 14, color: '#6b7280', marginBottom: 12 },
  taskerCard: { flexDirection: 'row', alignItems: 'center', backgroundColor: '#fff', borderRadius: 16, padding: 14, marginBottom: 12, borderWidth: 1, borderColor: '#f3f4f6', shadowColor: '#000', shadowOpacity: 0.04, shadowRadius: 8, elevation: 2 },
  taskerCardLeft: { position: 'relative' },
  taskerAvatar: { width: 56, height: 56, borderRadius: 28 },
  eliteBadge: { position: 'absolute', bottom: -4, left: 0, right: 0, backgroundColor: '#f59e0b', borderRadius: 4, alignItems: 'center' },
  eliteBadgeText: { fontSize: 8, fontWeight: '800', color: '#fff', paddingHorizontal: 2 },
  rankBadge: { position: 'absolute', top: -6, left: -6, backgroundColor: '#111827', borderRadius: 10, minWidth: 20, height: 20, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 5, borderWidth: 2, borderColor: '#fff' },
  rankBadgeText: { fontSize: 10, fontWeight: '800', color: '#fff' },
  taskerExp: { fontSize: 11, color: '#2563eb', fontWeight: '700' },
  taskerName: { fontSize: 16, fontWeight: '700', color: '#111827', marginBottom: 2 },
  ratingRow: { flexDirection: 'row', alignItems: 'center', gap: 3, marginBottom: 2 },
  ratingText: { fontSize: 13, fontWeight: '600', color: '#111827' },
  reviewCount: { fontSize: 12, color: '#6b7280' },
  taskerSkills: { fontSize: 12, color: '#6b7280' },
  taskerMinHint: { fontSize: 11, color: '#b45309', marginTop: 3, fontWeight: '600' },
  availStrip: { flexDirection: 'row', flexWrap: 'wrap', gap: 4, marginTop: 6 },
  availDay: { alignItems: 'center', paddingVertical: 3, paddingHorizontal: 5, borderRadius: 7, minWidth: 26 },
  availDayOn: { backgroundColor: '#dcfce7', borderWidth: 1, borderColor: '#86efac' },
  availDayOff: { backgroundColor: '#f3f4f6', borderWidth: 1, borderColor: '#e5e7eb' },
  availDow: { fontSize: 9, color: '#9ca3af', fontWeight: '700' },
  availDowOn: { color: '#059669' },
  availNum: { fontSize: 11, color: '#9ca3af', fontWeight: '800' },
  availNumOn: { color: '#047857' },
  notAvailText: { fontSize: 11, color: '#9ca3af', marginTop: 6, fontStyle: 'italic' },
  taskerCardRight: { alignItems: 'flex-end' },
  taskerRate: { fontSize: 18, fontWeight: '800', color: '#2563eb' },
  taskerRateLabel: { fontSize: 12, color: '#6b7280' },
  emptyTitle: { fontSize: 18, fontWeight: '700', color: '#374151', marginTop: 16 },
  emptyText: { fontSize: 14, color: '#9ca3af', marginTop: 6, textAlign: 'center' },
  notifyBadge: { flexDirection: 'row', alignItems: 'center', gap: 6, marginTop: 16, backgroundColor: '#ecfdf5', borderWidth: 1, borderColor: '#a7f3d0', borderRadius: 20, paddingHorizontal: 12, paddingVertical: 7 },
  notifyBadgeText: { fontSize: 12, fontWeight: '700', color: '#059669' },
  retryBtn: { marginTop: 20, backgroundColor: '#2563eb', borderRadius: 12, paddingHorizontal: 24, paddingVertical: 12 },
  retryBtnText: { color: '#fff', fontWeight: '600', fontSize: 15 },
  retryBtnGhost: { marginTop: 12, paddingHorizontal: 24, paddingVertical: 10 },
  retryBtnGhostText: { color: '#2563eb', fontWeight: '700', fontSize: 14 },
  otherDatesBanner: { flexDirection: 'row', alignItems: 'flex-start', gap: 8, backgroundColor: '#fffbeb', borderWidth: 1, borderColor: '#fde68a', borderRadius: 12, padding: 12, marginBottom: 12 },
  otherDatesBannerText: { flex: 1, fontSize: 13, color: '#92400e', lineHeight: 18 },
  taskerHero: { alignItems: 'center', backgroundColor: '#fff', paddingVertical: 28, paddingHorizontal: 20, borderBottomWidth: 1, borderBottomColor: '#f3f4f6' },
  taskerHeroAvatar: { width: 96, height: 96, borderRadius: 48, marginBottom: 12 },
  taskerHeroName: { fontSize: 22, fontWeight: '800', color: '#111827', marginBottom: 6 },
  taskerHeroRate: { fontSize: 20, fontWeight: '700', color: '#2563eb', marginTop: 6 },
  minChargeNotice: { flexDirection: 'row', alignItems: 'flex-start', gap: 8, backgroundColor: '#fffbeb', borderWidth: 1, borderColor: '#fde68a', borderRadius: 12, padding: 12, marginHorizontal: 16, marginTop: 12 },
  minChargeNoticeText: { flex: 1, fontSize: 12, color: '#92400e', lineHeight: 17 },
  bookingSummaryCard: { margin: 16, backgroundColor: '#eff6ff', borderRadius: 14, padding: 16 },
  bookingSummaryTitle: { fontSize: 14, fontWeight: '700', color: '#1d4ed8', marginBottom: 10 },
  bookingSummaryRow: { flexDirection: 'row', alignItems: 'center', gap: 8, marginBottom: 6 },
  bookingSummaryText: { fontSize: 14, color: '#374151' },
  section: { paddingHorizontal: 16, paddingVertical: 14, borderBottomWidth: 1, borderBottomColor: '#f3f4f6' },
  bioText: { fontSize: 14, color: '#374151', lineHeight: 22 },
  skillsWrap: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: 8 },
  skillBadge: { backgroundColor: '#f3f4f6', borderRadius: 8, paddingHorizontal: 12, paddingVertical: 6 },
  skillBadgeText: { fontSize: 13, color: '#374151' },
  portfolioThumb: { width: 120, height: 90, borderRadius: 10, marginRight: 10 },
  servicesHint: { fontSize: 13, color: '#6b7280', marginTop: 4, marginBottom: 10 },
  skillCard: { borderWidth: 1, borderColor: '#e5e7eb', borderRadius: 12, marginBottom: 10, overflow: 'hidden', backgroundColor: '#fff' },
  skillCardHeader: { flexDirection: 'row', alignItems: 'center', gap: 8, paddingHorizontal: 14, paddingVertical: 13 },
  skillCardTitle: { flex: 1, fontSize: 15, fontWeight: '600', color: '#111827' },
  skillCardRate: { fontSize: 13, fontWeight: '700', color: '#2563eb' },
  skillExpanded: { paddingHorizontal: 14, paddingBottom: 14, borderTopWidth: 1, borderTopColor: '#f3f4f6', paddingTop: 10 },
  skillCardExp: { fontSize: 14, color: '#4b5563', lineHeight: 20 },
  skillEmptyText: { fontSize: 13, color: '#9ca3af', fontStyle: 'italic', marginTop: 6 },
  catPhotoThumb: { width: 160, height: 120, borderRadius: 12, backgroundColor: '#e5e7eb' },
  catPhotoCaption: { fontSize: 12, color: '#6b7280', marginTop: 6 },
  confirmCard: { backgroundColor: '#fff', borderRadius: 16, padding: 18, marginBottom: 16, borderWidth: 1, borderColor: '#f3f4f6' },
  confirmTitle: { fontSize: 16, fontWeight: '700', color: '#111827', marginBottom: 14 },
  confirmRow: { flexDirection: 'row', alignItems: 'flex-start', gap: 10, marginBottom: 12 },
  confirmLabel: { fontSize: 12, color: '#9ca3af', marginBottom: 2 },
  confirmValue: { fontSize: 14, color: '#111827', fontWeight: '500' },
  confirmTaskerCard: { flexDirection: 'row', alignItems: 'center', backgroundColor: '#fff', borderRadius: 16, padding: 14, marginBottom: 16, borderWidth: 1, borderColor: '#f3f4f6' },
  confirmTaskerAvatar: { width: 52, height: 52, borderRadius: 26 },
  priceSummary: { backgroundColor: '#f0fdf4', borderRadius: 14, padding: 16, marginBottom: 16 },
  priceSummaryTitle: { fontSize: 15, fontWeight: '700', color: '#15803d', marginBottom: 4 },
  priceSummaryNote: { fontSize: 12, color: '#6b7280', marginBottom: 8 },
  priceSummaryRate: { fontSize: 24, fontWeight: '800', color: '#15803d' },
  geoBtn: { flexDirection: 'row', alignItems: 'center', gap: 10, backgroundColor: '#eff6ff', borderRadius: 12, borderWidth: 1, borderColor: '#bfdbfe', paddingHorizontal: 16, paddingVertical: 12, marginBottom: 20 },
  geoBtnText: { fontSize: 15, color: '#2563eb', fontWeight: '600', flex: 1 },
  savedBox: { backgroundColor: '#f9fafb', borderRadius: 12, borderWidth: 1, borderColor: '#e5e7eb', padding: 12, marginBottom: 20 },
  savedTitle: { fontSize: 13, fontWeight: '700', color: '#374151', marginBottom: 8 },
  savedRow: { flexDirection: 'row', alignItems: 'center', paddingVertical: 10, paddingHorizontal: 10, borderRadius: 10, borderWidth: 1, borderColor: '#e5e7eb', backgroundColor: '#fff', marginBottom: 8 },
  savedRowActive: { borderColor: '#2563eb', backgroundColor: '#eff6ff' },
  savedLabel: { fontSize: 14, fontWeight: '600', color: '#111827' },
  savedLine: { fontSize: 12, color: '#6b7280', marginTop: 2 },
  suggestionsBox: { backgroundColor: '#fff', borderRadius: 12, borderWidth: 1, borderColor: '#e5e7eb', marginTop: -12, marginBottom: 16, overflow: 'hidden' },
  suggestionRow: { flexDirection: 'row', alignItems: 'flex-start', gap: 8, paddingHorizontal: 14, paddingVertical: 12, borderBottomWidth: 1, borderBottomColor: '#f3f4f6' },
  suggestionText: { flex: 1, fontSize: 13, color: '#374151', lineHeight: 18 },
  // Photo upload styles
  photosRow: { flexDirection: 'row', flexWrap: 'wrap', gap: 10, marginBottom: 8 },
  photoThumbWrap: { position: 'relative', width: 80, height: 80 },
  photoThumb: { width: 80, height: 80, borderRadius: 12, backgroundColor: '#f3f4f6' },
  photoRemoveBtn: { position: 'absolute', top: -8, right: -8, backgroundColor: '#fff', borderRadius: 10 },
  photoAddBtn: { width: 80, height: 80, borderRadius: 12, borderWidth: 2, borderColor: '#bfdbfe', borderStyle: 'dashed', backgroundColor: '#eff6ff', alignItems: 'center', justifyContent: 'center', gap: 4 },
  photoAddText: { fontSize: 11, color: '#2563eb', fontWeight: '600' },

  // Premium photo-cover category card
  catCardPhoto: {
    width: '48%',
    aspectRatio: 1.2,
    borderRadius: 18,
    overflow: 'hidden',
    marginBottom: 10,
    position: 'relative',
    backgroundColor: '#e5e7eb',
    elevation: 2,
    shadowColor: '#000',
    shadowOffset: { width: 0, height: 2 },
    shadowOpacity: 0.08,
    shadowRadius: 6,
  },
  catCardPhotoImg: {
    width: '100%',
    height: '100%',
    resizeMode: 'cover',
  },
  catCardPhotoOverlay: {
    position: 'absolute',
    top: 0, left: 0, right: 0, bottom: 0,
    backgroundColor: 'rgba(0,0,0,0.35)',
  },
  catCardPhotoBadge: {
    position: 'absolute',
    top: 10,
    left: 10,
    backgroundColor: '#fff',
    borderRadius: 999,
    width: 32,
    height: 32,
    alignItems: 'center',
    justifyContent: 'center',
  },
  catCardPhotoTextWrap: {
    position: 'absolute',
    left: 12,
    right: 12,
    bottom: 12,
  },
  catCardPhotoName: {
    color: '#fff',
    fontSize: 16,
    fontWeight: '800',
    lineHeight: 20,
    textShadowColor: 'rgba(0,0,0,0.4)',
    textShadowRadius: 4,
  },
  catCardPhotoCount: {
    color: 'rgba(255,255,255,0.92)',
    fontSize: 12,
    fontWeight: '600',
    marginTop: 2,
  },

  // Landing hero (guest)
  heroHeader: { backgroundColor: '#fff', paddingHorizontal: 16, paddingTop: 10, paddingBottom: 10, borderBottomWidth: 1, borderBottomColor: '#eef2f7' },
  heroTopRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  heroBrand: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  heroLogo: { width: 36, height: 36, borderRadius: 10, backgroundColor: '#2563eb', alignItems: 'center', justifyContent: 'center' },
  heroBrandText: { color: '#0f172a', fontSize: 22, fontWeight: '800', letterSpacing: -0.4 },
  heroAuthBtns: { flexDirection: 'row', gap: 8, alignItems: 'center' },
  heroSearchBtn: { padding: 8, borderRadius: 10 },
  heroLoginBtn: { paddingHorizontal: 12, paddingVertical: 9, borderRadius: 10 },
  heroLoginBtnText: { color: '#2563eb', fontWeight: '700', fontSize: 15 },
  heroSignupBtn: { paddingHorizontal: 18, paddingVertical: 10, borderRadius: 12, backgroundColor: '#2563eb' },
  heroSignupBtnText: { color: '#fff', fontWeight: '700', fontSize: 15 },
  heroTitle: { color: '#fff', fontSize: 15, fontWeight: '800', lineHeight: 20, marginBottom: 3 },
  heroSubtitle: { color: 'rgba(255,255,255,0.85)', fontSize: 11, lineHeight: 15, marginBottom: 4 },

  // Focused scan header (installed PWA)
  scanHeader: { backgroundColor: '#2563eb', paddingHorizontal: 20, paddingTop: 44, paddingBottom: 20, alignItems: 'center' },
  scanLogo: { width: 56, height: 56, borderRadius: 16, backgroundColor: 'rgba(255,255,255,0.18)', alignItems: 'center', justifyContent: 'center', marginBottom: 10 },
  scanBrand: { color: '#fff', fontSize: 22, fontWeight: '800', letterSpacing: 0.3 },
  scanTagline: { color: 'rgba(255,255,255,0.9)', fontSize: 12, marginTop: 2 },
  browseAllBtn: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 8, backgroundColor: '#eff6ff', borderWidth: 1, borderColor: '#bfdbfe', borderRadius: 12, paddingVertical: 13, marginTop: 4 },
  browseAllText: { color: '#2563eb', fontWeight: '700', fontSize: 14 },
  bookingProviderBanner: { flexDirection: 'row', alignItems: 'flex-start', gap: 8, backgroundColor: '#eff6ff', borderWidth: 1, borderColor: '#bfdbfe', borderRadius: 12, paddingHorizontal: 12, paddingVertical: 10, marginBottom: 14 },
  bookingProviderText: { fontSize: 15, color: '#1e40af' },
  bookingProviderHint: { fontSize: 12, color: '#334155', marginTop: 4, lineHeight: 17 },
  bookingProviderMsgBtn: { flexDirection: 'row', alignItems: 'center', gap: 6, alignSelf: 'flex-start', marginTop: 8, paddingVertical: 6, paddingHorizontal: 10, borderRadius: 999, backgroundColor: '#fff', borderWidth: 1, borderColor: '#bfdbfe' },
  bookingProviderMsgText: { color: '#2563eb', fontWeight: '700', fontSize: 13 },
  noResults: { alignItems: 'center', paddingVertical: 28, paddingHorizontal: 16, gap: 8 },
  noResultsTitle: { fontSize: 15, fontWeight: '700', color: '#374151', textAlign: 'center' },
  noResultsSub: { fontSize: 13, color: '#6b7280', textAlign: 'center', marginBottom: 6 },
  noResultsBtn: { flexDirection: 'row', alignItems: 'center', gap: 6, backgroundColor: '#7c3aed', borderRadius: 999, paddingHorizontal: 16, paddingVertical: 9 },
  noResultsBtnText: { color: '#fff', fontWeight: '700', fontSize: 13 },

  // How it works section (landing)
  howItWorks: { backgroundColor: '#fff', borderRadius: 16, padding: 16, marginTop: 8, borderWidth: 1, borderColor: '#f3f4f6' },
  stepRow: { flexDirection: 'row', alignItems: 'flex-start', gap: 12, marginBottom: 12 },
  stepCircle: { width: 36, height: 36, borderRadius: 18, alignItems: 'center', justifyContent: 'center' },
  stepNum: { fontSize: 16, fontWeight: '800' },
  stepTitleSm: { fontSize: 15, fontWeight: '700', color: '#111827', marginBottom: 2 },
  stepDesc: { fontSize: 13, color: '#6b7280', lineHeight: 18 },

  corpCard: { width: '48%', aspectRatio: 1.2, borderRadius: 18, overflow: 'hidden', position: 'relative', backgroundColor: '#e5e7eb', elevation: 2 },
  corpCardImg: { width: '100%', height: '100%', resizeMode: 'cover' },
  corpCardOverlay: { position: 'absolute', top: 0, left: 0, right: 0, bottom: 0, backgroundColor: 'rgba(0,0,0,0.35)' },
  corpCardBadge: { position: 'absolute', top: 10, left: 10, backgroundColor: '#fff', borderRadius: 999, width: 32, height: 32, alignItems: 'center', justifyContent: 'center' },
  corpCardTextWrap: { position: 'absolute', left: 12, right: 12, bottom: 12 },
  corpCardName: { color: '#fff', fontSize: 16, fontWeight: '800', lineHeight: 20, textShadowColor: 'rgba(0,0,0,0.4)', textShadowRadius: 4 },
  corpCardCount: { color: 'rgba(255,255,255,0.92)', fontSize: 12, fontWeight: '600', marginTop: 2 },
  registerBanner: { flexDirection: 'row', gap: 10, backgroundColor: '#dbeafe', borderColor: '#bfdbfe', borderWidth: 1, padding: 14, borderRadius: 12, marginTop: 12, alignItems: 'flex-start' },
  registerBannerTitle: { fontSize: 15, fontWeight: '700', color: '#1d4ed8', marginBottom: 4 },
  registerBannerText: { fontSize: 13, color: '#1e40af', lineHeight: 18 },
});
