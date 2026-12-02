// Finigan's chart kit (shapes and specs shared with TheInformantGUI's lib/charts, which moves to
// hub-kit). 2px lines, <=24px bars with a 4px rounded data end, hairline grid, one value labelled,
// hover + keyboard tooltips, text in text colours only, a table view for every chart.
export { ChartCard, DataTable, Legend, type Column, type LegendItem } from "./ChartCard";
export { LineChart, type LineSeries, type Marker, type RefLine } from "./LineChart";
export { ColumnChart, type ColumnSeries } from "./ColumnChart";
export { MeterList, RankedBars, SegmentedBar, type BarRow, type MeterRow, type Segment } from "./Bars";
export { CalendarHeatmap } from "./CalendarHeatmap";
export { Sankey, type SankeyLink, type SankeyNode } from "./Sankey";
export { Sparkline, StatTile } from "./StatTile";
export * from "./colors";
export { compact } from "./scale";
