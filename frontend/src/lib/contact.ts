/** Packly's help number on WhatsApp, in international form without "+". */
const WHATSAPP = "201070672604";
const GREETING = "أهلًا، محتاج مساعدة في Packly";

export function whatsappUrl(text: string): string {
  return `https://wa.me/${WHATSAPP}?text=${encodeURIComponent(text)}`;
}

export const WHATSAPP_URL = whatsappUrl(GREETING);
