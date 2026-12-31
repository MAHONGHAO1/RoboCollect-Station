import type { Lang } from '../cockpit/i18n';
import type { TrafficLight } from './types';

let sharedAudioCtx: AudioContext | null = null;

function getAudioContext(): AudioContext | null {
  if (typeof window === 'undefined') return null;
  const Ctor =
    window.AudioContext ||
    (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
  if (!Ctor) return null;
  try {
    if (!sharedAudioCtx) sharedAudioCtx = new Ctor();
    if (sharedAudioCtx.state === 'suspended') {
      void sharedAudioCtx.resume();
    }
    return sharedAudioCtx;
  } catch {
    return null;
  }
}

function playTone(ctx: AudioContext, freq: number, startOffset: number, duration: number, gainPeak: number): void {
  const osc = ctx.createOscillator();
  const gain = ctx.createGain();
  const t0 = ctx.currentTime + startOffset;
  osc.type = 'sine';
  osc.frequency.setValueAtTime(freq, t0);
  gain.gain.setValueAtTime(0.001, t0);
  gain.gain.exponentialRampToValueAtTime(gainPeak, t0 + 0.015);
  gain.gain.exponentialRampToValueAtTime(0.001, t0 + duration);
  osc.connect(gain);
  gain.connect(ctx.destination);
  osc.start(t0);
  osc.stop(t0 + duration + 0.02);
}

export function playTrafficChime(light: TrafficLight): void {
  const ctx = getAudioContext();
  if (!ctx) return;
  try {
    if (light === 'green') {
      playTone(ctx, 880, 0.0, 0.14, 0.16);
      playTone(ctx, 1175, 0.09, 0.18, 0.14);
    } else if (light === 'yellow') {
      playTone(ctx, 620, 0.0, 0.12, 0.15);
      playTone(ctx, 620, 0.16, 0.12, 0.15);
    } else {
      playTone(ctx, 290, 0.0, 0.22, 0.22);
      playTone(ctx, 220, 0.24, 0.28, 0.22);
    }
  } catch {
    // Headless or blocked autoplay environments safely ignore audio errors
  }
}

export function speakFeedback(text: string, lang: Lang): void {
  if (typeof window === 'undefined' || !('speechSynthesis' in window) || !text.trim()) return;
  try {
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(text);
    utter.lang = lang === 'zh' ? 'zh-CN' : 'en-US';
    utter.rate = 1.08;
    window.speechSynthesis.speak(utter);
  } catch {
    // Ignore speech synthesis failures on unsupported OS voices
  }
}

export function announceEpisodeQC(
  light: TrafficLight,
  headline: string,
  lang: Lang,
  opts: { soundEnabled: boolean; voiceEnabled: boolean },
): void {
  if (opts.soundEnabled) playTrafficChime(light);
  if (opts.voiceEnabled) speakFeedback(headline, lang);
}
