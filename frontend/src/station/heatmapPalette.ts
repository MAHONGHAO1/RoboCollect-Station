import chroma from 'chroma-js';
import type { EpisodeQCReport } from './types';

export type StationTheme = 'dark' | 'light';
type QCLight = EpisodeQCReport['light'];

interface HeatmapCellVisual {
  background: string;
  color: string;
  borderColor: string;
}

interface HeatmapLegendStop {
  labelZh: string;
  labelEn: string;
  color: string;
}

interface TrafficLightPalette {
  border: string;
  surface: string;
  badgeBg: string;
  badgeInk: string;
  ink: string;
  chipBorder: string;
  divider: string;
  labelZh: string;
  labelEn: string;
}

const DARK_HEAT_SCALE = chroma
  .scale(['#0c4a6e', '#0ea5e9', '#10b981', '#eab308', '#f59e0b'])
  .mode('lab');

const LIGHT_HEAT_SCALE = chroma
  .scale(['#bae6fd', '#38bdf8', '#10b981', '#f59e0b', '#d97706'])
  .mode('lab');

function pickAccessibleInk(bgHex: string, theme: StationTheme): string {
  const lightInk = '#f8fafc';
  const darkInk = '#0b0d10';
  const cLight = chroma.contrast(bgHex, lightInk);
  const cDark = chroma.contrast(bgHex, darkInk);
  if (theme === 'dark') {
    return cLight >= cDark ? lightInk : darkInk;
  }
  return cDark >= cLight ? darkInk : lightInk;
}

export function getHeatmapCellVisual(
  count: number,
  maxCount: number,
  theme: StationTheme,
  isCold: boolean,
): HeatmapCellVisual {
  const coldBorder = theme === 'dark' ? '#fb7185' : '#e11d48';
  if (!Number.isFinite(count) || count <= 0) {
    return {
      background: theme === 'dark' ? 'rgba(148, 163, 184, 0.07)' : 'rgba(15, 23, 42, 0.045)',
      color: isCold ? coldBorder : 'var(--fg-muted)',
      borderColor: isCold
        ? coldBorder
        : theme === 'dark'
          ? 'rgba(148, 163, 184, 0.16)'
          : 'rgba(15, 23, 42, 0.11)',
    };
  }
  const safeMax = Number.isFinite(maxCount) && maxCount > 0 ? maxCount : 1;
  const ratio = Math.min(1, Math.max(0.08, count / safeMax));
  const scale = theme === 'dark' ? DARK_HEAT_SCALE : LIGHT_HEAT_SCALE;
  const base = scale(ratio);
  const bgHex = base.hex();
  const border = isCold ? coldBorder : base.brighten(theme === 'dark' ? 0.55 : -0.45).hex();
  return {
    background: base.alpha(theme === 'dark' ? 0.88 : 0.92).css(),
    color: pickAccessibleInk(bgHex, theme),
    borderColor: border,
  };
}

export function getHeatmapLegendStops(theme: StationTheme): HeatmapLegendStop[] {
  const scale = theme === 'dark' ? DARK_HEAT_SCALE : LIGHT_HEAT_SCALE;
  return [
    {
      labelZh: '空',
      labelEn: '0',
      color: theme === 'dark' ? 'rgba(148, 163, 184, 0.14)' : 'rgba(15, 23, 42, 0.08)',
    },
    { labelZh: '低', labelEn: 'Low', color: scale(0.18).hex() },
    { labelZh: '中', labelEn: 'Mid', color: scale(0.5).hex() },
    { labelZh: '高', labelEn: 'High', color: scale(0.78).hex() },
    { labelZh: '密', labelEn: 'Peak', color: scale(1.0).hex() },
  ];
}

const LIGHT_SEEDS: Record<
  QCLight,
  { seed: string; badgeHex: string; lightInkHex: string; labelZh: string; labelEn: string }
> = {
  green: {
    seed: '#10b981',
    badgeHex: '#047857',
    lightInkHex: '#065f46',
    labelZh: '绿灯通过',
    labelEn: 'GREEN PASS',
  },
  yellow: {
    seed: '#f59e0b',
    badgeHex: '#b45309',
    lightInkHex: '#92400e',
    labelZh: '黄灯提醒',
    labelEn: 'YELLOW WARN',
  },
  red: {
    seed: '#ef4444',
    badgeHex: '#b91c1c',
    lightInkHex: '#991b1b',
    labelZh: '红灯拦截',
    labelEn: 'RED BLOCK',
  },
};

export function getTrafficLightPalette(
  light: QCLight,
  theme: StationTheme,
): TrafficLightPalette {
  const { seed, badgeHex, lightInkHex, labelZh, labelEn } = LIGHT_SEEDS[light];
  const base = chroma(seed);
  if (theme === 'dark') {
    return {
      border: base.alpha(0.72).css(),
      surface: base.alpha(light === 'red' ? 0.15 : 0.11).css(),
      badgeBg: badgeHex,
      badgeInk: '#ffffff',
      ink: base.brighten(0.85).hex(),
      chipBorder: base.alpha(0.58).css(),
      divider: base.alpha(0.32).css(),
      labelZh,
      labelEn,
    };
  }
  return {
    border: base.darken(0.35).alpha(0.75).css(),
    surface: base.alpha(light === 'red' ? 0.1 : 0.09).css(),
    badgeBg: badgeHex,
    badgeInk: '#ffffff',
    ink: lightInkHex,
    chipBorder: chroma(lightInkHex).alpha(0.5).css(),
    divider: base.alpha(0.28).css(),
    labelZh,
    labelEn,
  };
}
