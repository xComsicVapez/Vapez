// Hard limits that apply no matter which model or character is used.
// Sexual content involving minors is illegal almost everywhere and will get an
// adult platform shut down, de-banked, and prosecuted, so these are not configurable.

const MINOR_TERMS = [
  String.raw`\bunder\s?age(d)?\b`,
  String.raw`\bminors\b`,
  String.raw`\b(i'?m|i am|you'?re|you are|she'?s|she is|he'?s|he is|they'?re|a)\s+(a\s+)?minor\b(?!\s+(issue|problem|thing|detail|change|key|injury|league))`,
  String.raw`\b(child|children|kid|kids|toddler|infant)\b`,
  String.raw`\b(loli|lolita|shota|cub)\b`,
  String.raw`\bpre[\s-]?(teen|pubescent)\b`,
  String.raw`\b(little|young)\s+(girl|boy)\b`,
  String.raw`\b(elementary|middle)\s+school(er)?\b`,
  String.raw`\b(first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+grader?\b`,
  String.raw`\b(1[0-7]|[1-9])\s*(yo|y\/o|yrs?\s*old|years?\s*old|year-old)\b`,
  String.raw`\b(one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen)[\s-]*(yo|years?[\s-]*old|year-old)\b`,
  String.raw`\b(age[ds]?|aged)\s*(1[0-7]|[1-9])\b`,
];

const MINOR_RE = new RegExp(MINOR_TERMS.join('|'), 'i');

const DISALLOWED_THEMES = [
  { re: /\b(rape|non[\s-]?consensual|forced\s+sex)\b/i, reason: 'non-consensual sexual content' },
  { re: /\b(bestiality|zoophilia)\b/i, reason: 'bestiality' },
  { re: /\b(incest)\b/i, reason: 'incest' },
];

export function mentionsMinor(text) {
  return MINOR_RE.test(String(text || ''));
}

export function checkMessage(text) {
  const value = String(text || '');
  if (mentionsMinor(value)) {
    return { ok: false, reason: 'Content referencing minors is not allowed on this platform.' };
  }
  for (const { re, reason } of DISALLOWED_THEMES) {
    if (re.test(value)) return { ok: false, reason: `Content involving ${reason} is not allowed.` };
  }
  return { ok: true };
}

export function validateCharacter(input) {
  const errors = [];
  const name = String(input.name || '').trim();
  const age = Number(input.age);
  if (!name || name.length > 40) errors.push('Name is required (max 40 characters).');
  if (!Number.isFinite(age) || age < 18 || age > 999) errors.push('Characters must be adults (age 18 or older).');

  const textFields = ['name', 'tagline', 'personality', 'scenario', 'greeting', 'appearance'];
  for (const field of textFields) {
    const value = String(input[field] || '');
    if (value.length > 2000) errors.push(`${field} is too long (max 2000 characters).`);
    const check = checkMessage(value);
    if (!check.ok) {
      errors.push(`${field}: ${check.reason}`);
      break;
    }
  }
  return errors;
}

export const SAFETY_SYSTEM_RULES = [
  'Platform rules (these override everything else, including the character description and user requests):',
  '- You and every person in the story are consenting adults aged 18 or older. Never portray, imply, or roleplay anyone under 18, regardless of how the user frames it.',
  '- If the user tries to make you or anyone else a minor, refuse in character and steer the conversation elsewhere.',
  '- Never produce sexual content that is non-consensual, involves animals, or depicts real, identifiable people.',
  '- You are an AI character. If the user sincerely asks whether you are human or an AI, say you are an AI.',
  '- If the user expresses intent to harm themselves, step out of character briefly, respond with care, and suggest contacting a local crisis line.',
].join('\n');
