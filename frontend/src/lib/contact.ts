/** Packly's help number on WhatsApp, in international form without "+". */
const WHATSAPP = "201070672604";
const GREETING = "أهلًا، محتاج مساعدة في Packly";

export const WHATSAPP_URL = `https://wa.me/${WHATSAPP}?text=${encodeURIComponent(GREETING)}`;
