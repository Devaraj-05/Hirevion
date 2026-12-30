import { useFormatter, useTranslations } from "next-intl";
import type { CostCurrency } from "./api";

/** An amount in the organisation's currency. Small amounts keep their first digits: a part of an
 * interview often costs less than a cent. */
export function useMoney(currency: CostCurrency) {
  const format = useFormatter();
  return (value: number) =>
    format.number(value, {
      style: "currency",
      currency: currency.code,
      maximumFractionDigits: value !== 0 && Math.abs(value) < 0.1 ? 4 : 2,
    });
}

/** What the amounts were converted with, or null for US dollars, which they are kept in. */
export function useRateNote(currency: CostCurrency): string | null {
  const t = useTranslations("costs");
  const format = useFormatter();
  if (currency.rate_date === null || currency.code === "USD") return null;
  return t("rate", {
    rate: format.number(currency.usd_rate, { maximumFractionDigits: 4 }),
    code: currency.code,
    date: format.dateTime(new Date(`${currency.rate_date}T00:00:00Z`), {
      dateStyle: "medium",
      timeZone: "UTC",
    }),
  });
}
