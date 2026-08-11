import React, { useState, useCallback } from 'react';
import { useMetricsData } from '../../../hooks/useMetricsData';
import { WidgetSkeleton, WidgetError, WidgetEmpty } from './WidgetBase';
import { PieChart, Pie, Cell, Sector, Tooltip } from 'recharts';
import SafeResponsiveContainer from './SafeResponsiveContainer';

const COLORS = ['#a78bfa', '#6ee7b7', '#60a5fa', '#f59e0b', '#f87171', '#34d399', '#e879f9', '#38bdf8'];

function CustomTooltip({ active, payload }) {
  if (!active || !payload?.length) return null;
  const item = payload[0];
  return (
    <div style={{ background: '#1a1a24', border: '1px solid #2a2a3a', borderRadius: 8, padding: '7px 12px', fontSize: 12, boxShadow: '0 8px 24px rgba(0,0,0,.6)', pointerEvents: 'none' }}>
      <div style={{ fontWeight: 600, color: '#e4e4ef', marginBottom: 2 }}>{item.name}</div>
      <div style={{ color: '#9494aa' }}>
        <span style={{ color: item.payload.fill, fontWeight: 700 }}>{item.value.toLocaleString()}</span>
        <span style={{ marginLeft: 6, color: '#6a6a7e' }}>({item.payload.pct}%)</span>
      </div>
    </div>
  );
}

function ActiveShape(props) {
  const { cx, cy, innerRadius, outerRadius, startAngle, endAngle, fill } = props;
  return (
    <Sector
      cx={cx}
      cy={cy}
      innerRadius={innerRadius - 2}
      outerRadius={outerRadius + 5}
      startAngle={startAngle}
      endAngle={endAngle}
      fill={fill}
    />
  );
}

export default function TaskUsageWidget({ settings = {} }) {
  const { data, loading, error } = useMetricsData('getEngineering', { period_days: settings.period_days || 30 });
  const taskUsage = data?.task_usage;
  const [activeIndex, setActiveIndex] = useState(null);
  const [hoveredLegend, setHoveredLegend] = useState(null);

  const handlePieEnter = useCallback((_, index) => setActiveIndex(index), []);
  const handlePieLeave = useCallback(() => setActiveIndex(null), []);

  if (loading) return <WidgetSkeleton />;
  if (error) return <WidgetError message={error} />;
  if (!taskUsage) return <WidgetEmpty />;

  const total = taskUsage.total_events || 0;
  const raw = Object.entries(taskUsage.event_type_distribution || {})
    .map(([name, value]) => ({ name: name.replace(/_/g, ' '), value }))
    .sort((a, b) => b.value - a.value)
    .slice(0, 8);

  if (raw.length === 0) return <WidgetEmpty message="No task data" />;

  const chartData = raw.map((d) => ({
    ...d,
    fill: COLORS[raw.indexOf(d) % COLORS.length],
    pct: total > 0 ? Math.round((d.value / total) * 100) : 0,
  }));

  const hovIdx = hoveredLegend != null ? hoveredLegend : activeIndex;

  return (
    <div className="p-4 flex flex-col gap-3 h-full">
      {/* Total header */}
      <div className="flex items-baseline gap-2">
        <span className="text-2xl font-bold text-text">{total.toLocaleString()}</span>
        <span className="text-xs text-text-3">total events</span>
      </div>

      <div className="flex items-center gap-3 flex-1">
        {/* Donut chart */}
        <div className="relative shrink-0" style={{ width: 110, height: 110 }}>
          <SafeResponsiveContainer width="100%" height="100%" minWidth={1} minHeight={1}>
            <PieChart>
              <Pie
                data={chartData}
                cx="50%"
                cy="50%"
                innerRadius={32}
                outerRadius={48}
                dataKey="value"
                paddingAngle={2}
                startAngle={90}
                endAngle={-270}
                activeIndex={hovIdx}
                activeShape={<ActiveShape />}
                onMouseEnter={handlePieEnter}
                onMouseLeave={handlePieLeave}
              >
                {chartData.map((entry, i) => (
                  <Cell
                    key={i}
                    fill={entry.fill}
                    stroke="transparent"
                    opacity={hovIdx != null && hovIdx !== i ? 0.3 : 1}
                    style={{ transition: 'opacity 0.15s', cursor: 'pointer' }}
                  />
                ))}
              </Pie>
              <Tooltip
                content={<CustomTooltip />}
                wrapperStyle={{ zIndex: 1000, pointerEvents: 'none' }}
                allowEscapeViewBox={{ x: true, y: true }}
              />
            </PieChart>
          </SafeResponsiveContainer>
          {/* Center label */}
          <div className="absolute inset-0 flex flex-col items-center justify-center pointer-events-none">
            {hovIdx != null ? (
              <>
                <span className="text-sm font-bold text-text leading-tight">{chartData[hovIdx]?.pct}%</span>
                <span className="text-[9px] text-text-3 leading-none">of total</span>
              </>
            ) : (
              <>
                <span className="text-sm font-bold text-text leading-tight">{chartData.length}</span>
                <span className="text-[9px] text-text-3 leading-none">types</span>
              </>
            )}
          </div>
        </div>

        {/* Custom legend */}
        <div className="flex-1 min-w-0 space-y-1 overflow-hidden">
          {chartData.map((d, i) => (
            <button
              key={d.name}
              onMouseEnter={() => setHoveredLegend(i)}
              onMouseLeave={() => setHoveredLegend(null)}
              className="flex w-full items-center gap-1.5 rounded px-1 py-0.5 text-left transition-colors hover:bg-surface-2"
              style={{ opacity: hovIdx != null && hovIdx !== i ? 0.35 : 1, transition: 'opacity 0.15s' }}
            >
              <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: d.fill }} />
              <span className="flex-1 min-w-0 truncate text-[11px] text-text-2 capitalize">{d.name}</span>
              <span className="shrink-0 text-[11px] font-semibold text-text">{d.value.toLocaleString()}</span>
              <span className="shrink-0 text-[10px] text-text-3 w-7 text-right">{d.pct}%</span>
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
