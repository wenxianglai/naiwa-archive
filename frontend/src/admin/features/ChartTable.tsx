import type { ReactNode } from 'react';
import { useState } from 'react';
import '../styles/chartTable.css';

interface ChartTableProps {
  readonly title: ReactNode;
  readonly label: string;
  readonly columns: readonly string[];
  readonly rows: readonly (readonly (string | number)[])[];
  readonly children: ReactNode;
}

export function ChartTable({ title, label, columns, rows, children }: ChartTableProps) {
  const [table, setTable] = useState(false);
  return (
    <>
      <div className="head chart-head">
        {title}
        <button className="chart-switch" type="button" onClick={() => setTable(!table)}>
          {table ? '图表' : '表格'}
        </button>
      </div>
      {table ? (
        <div className="chart-values" tabIndex={0}>
          <table aria-label={label}>
            <thead><tr>{columns.map((name) => <th scope="col" key={name}>{name}</th>)}</tr></thead>
            <tbody>
              {rows.map(([name, ...values]) => (
                <tr key={name}>
                  <th scope="row">{name}</th>
                  {values.map((value, index) => <td key={columns[index + 1]}>{value}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : children}
    </>
  );
}
