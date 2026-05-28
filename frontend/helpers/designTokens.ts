export const colors = {
  // App backgrounds
  background: '#F0F4FF',
  surface: '#FFFFFF',
  card: '#FFFFFF',
  border: '#E4E2F5',

  // Brand accents
  accent: '#3D8BF5',
  accentHover: '#2B6FDF',
  accentTeal: '#00C9A7',

  // Text
  textPrimary: '#1A1A2E',
  textMuted: '#6B7280',

  // Status
  success: '#00C9A7',
  danger: '#EF4444',
  warning: '#F59E0B',
  info: '#3D8BF5',

  // Auth screens (light theme — kept separate)
  primary: '#F0F4FF',
  authSurface: '#FFFFFF',
  authBorder: '#E4E2F5',
  authTextPrimary: '#1A1A2E',
  authTextMuted: '#6B7280',
} as const;

/** Blue → teal gradient used on primary buttons and key accent elements. */
export const accentGradient: [string, string] = ['#3D8BF5', '#00C9A7'];

export const spacing = {
  xs: 4,
  sm: 8,
  md: 16,
  lg: 24,
  xl: 40,
} as const;

export const radius = {
  sm: 6,
  md: 12,
  lg: 20,
} as const;

export const typography = {
  title: { fontSize: 28, fontWeight: '700' as const },
  headline: { fontSize: 18, fontWeight: '600' as const },
  body: { fontSize: 16, fontWeight: '400' as const },
  caption: { fontSize: 13, fontWeight: '400' as const },
  mono: { fontSize: 14, fontFamily: 'monospace' as const },
} as const;

export const shadow = {
  card: {
    shadowColor: '#000',
    shadowOffset: { width: 0, height: 2 },
    shadowOpacity: 0.08,
    shadowRadius: 8,
    elevation: 3,
  },
} as const;
