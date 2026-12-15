export type Lang = 'zh' | 'en';

export function pickText(lang: Lang, zh: string, en: string): string {
  return lang === 'en' ? en : zh;
}

export function stateBadgeStyle(state: string): { bg: string; fg: string } {
  switch (state) {
    case 'ARMED':
      return { bg: 'var(--ok-soft)', fg: 'var(--ok)' };
    case 'RECORDING':
      return { bg: 'var(--accent-soft)', fg: 'var(--accent)' };
    case 'DEGRADED':
      return { bg: 'var(--warn-soft)', fg: 'var(--warn)' };
    case 'QUARANTINED':
      return { bg: 'var(--danger-soft)', fg: 'var(--danger)' };
    default:
      return { bg: 'var(--bg-muted)', fg: 'var(--fg-secondary)' };
  }
}
