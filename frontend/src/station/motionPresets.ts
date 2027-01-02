import type { Transition } from 'motion/react';

export const SPRING_TACTILE: Transition = {
  type: 'spring',
  stiffness: 520,
  damping: 32,
  mass: 0.55,
};

export const SPRING_HERO: Transition = {
  type: 'spring',
  stiffness: 400,
  damping: 32,
  mass: 0.75,
};

export const SPRING_CELL: Transition = {
  type: 'spring',
  stiffness: 460,
  damping: 28,
  mass: 0.5,
};

export const EASE_DRAWER: Transition = {
  duration: 0.2,
  ease: [0.22, 1, 0.36, 1],
};

export const BUTTON_TAP = { scale: 0.975 };
export const BUTTON_HOVER = { y: -0.5 };
