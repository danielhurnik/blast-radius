import { useLayoutEffect, useRef, useState, type RefObject } from 'react';

export interface Size {
  width: number;
  height: number;
}

/** The size of an element in pixels, kept up to date. It is known before the first paint, so nothing jumps. */
export function useSize<T extends HTMLElement>(initial: Size): [RefObject<T | null>, Size] {
  const element = useRef<T>(null);
  const [size, setSize] = useState(initial);

  useLayoutEffect(() => {
    if (!element.current) return;
    const measure = ({ width, height }: Size) => {
      if (width > 0 && height > 0) setSize({ width: Math.round(width), height: Math.round(height) });
    };
    measure(element.current.getBoundingClientRect());
    const observer = new ResizeObserver(([entry]) => measure(entry!.contentRect));
    observer.observe(element.current);
    return () => observer.disconnect();
  }, []);

  return [element, size];
}
