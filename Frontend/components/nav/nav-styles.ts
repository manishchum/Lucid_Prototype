import { cva } from "class-variance-authority";

/** Hide an element when the sidebar is collapsed to the icon rail. */
export const RAIL_HIDDEN = "group-data-[collapsible=icon]:hidden";

/** Keyboard focus ring shared by every interactive element in the sidebar. */
export const FOCUS_RING = "outline-none focus-visible:ring-2 focus-visible:ring-lucid/40";

// Hover and the current page turn Lucid blue (text, pill and icon).
// Icon colour uses single-selector variants: stacked ones (hover:[&>svg]:) compile to `svg:hover`.
const SELECTED_AND_HOVER =
  "hover:bg-lucid-soft hover:text-lucid active:bg-lucid-pressed " +
  "data-[active=true]:bg-lucid-soft data-[active=true]:font-semibold data-[active=true]:text-lucid";
const ICON_BASE = "[&>svg]:!size-[18px] [&>svg]:stroke-[1.6]";

/** One row style for the whole sidebar: `top` rows sit in the main list, `sub` rows sit under a group. */
export const navRowVariants = cva(
  `gap-2.5 rounded-[10px] text-[14px] font-medium ${SELECTED_AND_HOVER} ${ICON_BASE}`,
  {
    variants: {
      level: {
        top:
          "h-10 px-3 text-slate-800 [&>svg]:text-slate-700 [&:hover>svg]:!text-lucid [&[data-active=true]>svg]:!text-lucid " +
          "group-data-[collapsible=icon]:!size-11 group-data-[collapsible=icon]:!p-0 group-data-[collapsible=icon]:justify-center",
        sub: "h-9 px-2 text-slate-700 [&>svg]:!text-lucid",
      },
    },
    defaultVariants: { level: "top" },
  }
);
