import { forwardRef, type ComponentProps } from "react";
import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";
import * as H from "@radix-ui/react-hover-card";
export {
  Root as Collapsible,
  Content as CollapsibleContent,
  Trigger as CollapsibleTrigger,
} from "@radix-ui/react-collapsible";
export const cn = (...values: ClassValue[]) => twMerge(clsx(...values));
export const HoverCard = H.Root;
export const HoverCardTrigger = H.Trigger;
export const HoverCardContent = (p: ComponentProps<typeof H.Content>) => (
  <H.Portal>
    <H.Content sideOffset={6} {...p} className={cn("popover", p.className)} />
  </H.Portal>
);
export const Progress = ({ value, className }: { value: number; className?: string }) => (
  <progress max={100} value={value} className={className} />
);
export const Button = forwardRef<
  HTMLButtonElement,
  ComponentProps<"button"> & { variant?: string; size?: string }
>(({ variant, size, ...p }, ref) => <button ref={ref} {...p} />);
