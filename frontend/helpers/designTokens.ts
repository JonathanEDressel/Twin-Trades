import { Platform, type TextStyle, type ViewStyle } from 'react-native';

/**
 * Twin Trades design tokens.
 *
 * A calm dark theme taken from the logo: near-black space, quiet surfaces, and the
 * brand's blue and teal used sparingly (blue for actions, teal for gains). One accent
 * per screen, generous spacing, hairline separators instead of heavy borders and shadows.
 */
export const colors = {
  // Surfaces, darkest to lightest
  background: '#07090D',
  surface: '#0F131A',
  surfaceRaised: '#161B24',
  surfacePressed: '#1C2230',
  card: '#0F131A',
  border: '#1C222D',
  borderStrong: '#2A3140',
  overlay: 'rgba(2, 4, 8, 0.72)',

  // Brand
  accent: '#4C93F7',
  accentHover: '#6AA6F8',
  accentSoft: 'rgba(76, 147, 247, 0.14)',
  accentTeal: '#25D7A9',
  tealSoft: 'rgba(37, 215, 169, 0.13)',

  // Text
  textPrimary: '#F3F5F8',
  textSecondary: '#B6BECA',
  textMuted: '#7E8796',
  textFaint: '#4E5664',
  onLight: '#07090D', // text on the light primary button

  // Status
  success: '#25D7A9',
  danger: '#FF6262',
  dangerSoft: 'rgba(255, 98, 98, 0.13)',
  warning: '#F5B544',
  warningSoft: 'rgba(245, 181, 68, 0.13)',
  info: '#4C93F7',

  // Auth screens share the app theme now (names kept for older screens)
  primary: '#07090D',
  authSurface: '#0F131A',
  authBorder: '#1C222D',
  authTextPrimary: '#F3F5F8',
  authTextMuted: '#7E8796',
} as const;

/** Blue → teal, the logo's two halves. For small accents only (marks, chart lines). */
export const accentGradient: [string, string] = ['#3C7FF2', '#25D7A9'];

export const spacing = {
  xs: 4,
  sm: 8,
  md: 16,
  lg: 24,
  xl: 40,
  xxl: 56,
} as const;

export const radius = {
  sm: 8,
  md: 14,
  lg: 22,
  pill: 999,
} as const;

export const typography = {
  display: { fontSize: 34, fontWeight: '700' as const, letterSpacing: -0.8 },
  title: { fontSize: 28, fontWeight: '700' as const, letterSpacing: -0.5 },
  headline: { fontSize: 17, fontWeight: '600' as const, letterSpacing: -0.2 },
  body: { fontSize: 16, fontWeight: '400' as const },
  callout: { fontSize: 15, fontWeight: '400' as const },
  caption: { fontSize: 13, fontWeight: '400' as const },
  overline: { fontSize: 11, fontWeight: '700' as const, letterSpacing: 1.4, textTransform: 'uppercase' as const },
  mono: { fontSize: 14, fontFamily: 'monospace' as const },
  /** Numbers that change or line up (prices, percentages). */
  number: { fontVariant: ['tabular-nums'] as TextStyle['fontVariant'] },
} as const;

/** A black drop shadow: shadow* props on iOS, CSS boxShadow on the web (where shadow* is deprecated). */
export function dropShadow(offsetY: number, radius: number, opacity: number): ViewStyle {
  return Platform.OS === 'web'
    ? ({ boxShadow: `0px ${offsetY}px ${radius}px rgba(0, 0, 0, ${opacity})` } as ViewStyle)
    : { shadowColor: '#000', shadowOffset: { width: 0, height: offsetY }, shadowOpacity: opacity, shadowRadius: radius, elevation: 0 };
}

export const shadow = {
  // On a dark theme shadows barely read; separation comes from surface colour and hairlines.
  card: dropShadow(8, 18, 0.25),
} as const;

export const layout = {
  /** Space kept clear at the bottom of tab screens for the floating tab bar. */
  tabBarClearance: 112,
  screenPadding: 20,
} as const;
