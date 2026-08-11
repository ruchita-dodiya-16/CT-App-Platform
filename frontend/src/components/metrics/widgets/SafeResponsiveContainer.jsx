import React, { useEffect, useRef, useState } from 'react';

export default function SafeResponsiveContainer({ children, ...props }) {
  const ref = useRef(null);
  const [size, setSize] = useState({ width: 0, height: 0 });

  useEffect(() => {
    const element = ref.current;
    if (!element) return undefined;

    const updateSize = () => {
      const rect = element.getBoundingClientRect();
      setSize({
        width: Math.floor(rect.width),
        height: Math.floor(rect.height),
      });
    };

    updateSize();
    const observer = new ResizeObserver(updateSize);
    observer.observe(element);

    return () => observer.disconnect();
  }, []);

  const width = typeof props.width === 'number' ? props.width : size.width;
  const height = typeof props.height === 'number' ? props.height : size.height;
  const chart = width > 0 && height > 0
    ? React.cloneElement(children, { width, height })
    : null;

  return (
    <div
      ref={ref}
      className="min-h-px min-w-px"
      style={{
        width: typeof props.width === 'number' ? props.width : '100%',
        height: typeof props.height === 'number' ? props.height : '100%',
      }}
    >
      {chart}
    </div>
  );
}
