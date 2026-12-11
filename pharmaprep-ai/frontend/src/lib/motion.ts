import { useReducedMotion } from 'motion/react';

export const spring = { type: 'spring' as const, stiffness: 260, damping: 26, mass: 0.9 };

export const pageVariants = {
  initial: { opacity: 0, y: 14 },
  animate: { opacity: 1, y: 0, transition: { duration: 0.34, ease: [0.22, 1, 0.36, 1] as const } },
  exit: { opacity: 0, y: -8, transition: { duration: 0.16 } },
};

export const fadeUp = {
  initial: { opacity: 0, y: 12 },
  animate: { opacity: 1, y: 0 },
};

export const stagger = {
  animate: { transition: { staggerChildren: 0.045, delayChildren: 0.03 } },
};

export const modalVariants = {
  initial: { opacity: 0, scale: 0.94, y: 16 },
  animate: { opacity: 1, scale: 1, y: 0, transition: spring },
  exit: { opacity: 0, scale: 0.96, y: 8, transition: { duration: 0.14 } },
};

/** Returns motion-safe variants: no transforms when the user prefers reduced motion. */
export function useMotion() {
  const reduced = useReducedMotion();
  return {
    reduced: !!reduced,
    page: reduced ? { initial: { opacity: 0 }, animate: { opacity: 1, transition: { duration: 0.12 } }, exit: { opacity: 0 } } : pageVariants,
    item: reduced ? { initial: { opacity: 0 }, animate: { opacity: 1 } } : fadeUp,
    list: reduced ? {} : stagger,
    modal: reduced ? { initial: { opacity: 0 }, animate: { opacity: 1 }, exit: { opacity: 0 } } : modalVariants,
  };
}
