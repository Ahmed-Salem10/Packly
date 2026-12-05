import type { ComponentType } from "react";
import { HomeIcon } from "../components/icons";

export interface NavItem {
  to: string;
  label: string;
  Icon: ComponentType<{ size?: number }>;
  end?: boolean;
}

export const NAV_ITEMS: NavItem[] = [{ to: "/", label: "الرئيسية", Icon: HomeIcon, end: true }];
