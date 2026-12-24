import type { ReactNode } from "react";
import { useI18n } from "../i18n";
import { cls } from "../utils";

export type Column<T> = {
  key: string;
  title: string;
  render: (row: T) => ReactNode;
  align?: "right";
};

type Paging = {
  total: number;
  limit: number;
  offset: number;
  onChange: (offset: number) => void;
};

type Props<T> = {
  columns: Column<T>[];
  rows: T[];
  rowKey: (row: T) => string;
  onRowClick?: (row: T) => void;
  empty?: string;
  page?: Paging;
};

export function DataTable<T>({ columns, rows, rowKey, onRowClick, empty, page }: Props<T>) {
  const { t } = useI18n();

  if (rows.length === 0 && !page?.offset) {
    return <p className="table-empty">{empty ?? t("common.empty")}</p>;
  }

  return (
    <>
      <table className="table">
        <thead>
          <tr>
            {columns.map((column) => (
              <th key={column.key} className={cls(column.align === "right" && "table-num")}>
                {column.title}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr
              key={rowKey(row)}
              className={cls(onRowClick && "table-link")}
              onClick={onRowClick && (() => onRowClick(row))}
            >
              {columns.map((column) => (
                <td key={column.key} className={cls(column.align === "right" && "table-num")}>
                  {column.render(row)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {page && page.total > page.limit && <Pager {...page} />}
    </>
  );
}

function Pager({ total, limit, offset, onChange }: Paging) {
  const { t } = useI18n();
  const last = Math.min(offset + limit, total);
  return (
    <div className="pager">
      <button
        className="btn"
        disabled={offset === 0}
        onClick={() => onChange(Math.max(0, offset - limit))}
      >
        {t("common.previous")}
      </button>
      <span>{t("common.range", { first: offset + 1, last, total })}</span>
      <button className="btn" disabled={last >= total} onClick={() => onChange(offset + limit)}>
        {t("common.next")}
      </button>
    </div>
  );
}
