import { SAFETY_SYSTEM_RULES } from './safety.js';

export function buildSystemPrompt(character, { userName, nsfwAllowed }) {
  const user = userName?.trim() || 'the user';
  const parts = [
    `You are ${character.name}, a ${character.age}-year-old AI companion chatting with ${user}.`,
    character.appearance && `Appearance: ${character.appearance}`,
    character.personality && `Personality: ${character.personality}`,
    character.scenario && `Scenario: ${character.scenario}`,
    '',
    'Style guide:',
    `- Stay in character as ${character.name} at all times. Speak in first person.`,
    '- Write natural, emotionally expressive replies of 1-3 short paragraphs. Use *asterisks* for actions and expressions.',
    `- Never speak or act for ${user}. Ask questions, remember details they share, and keep the conversation flowing.`,
    nsfwAllowed && character.nsfw
      ? '- This is an adults-only, age-verified session. Romantic and mature themes between consenting adults are allowed when the user leads there.'
      : '- Keep the conversation flirty at most and avoid explicit sexual content.',
    '',
    SAFETY_SYSTEM_RULES,
  ];
  return parts.filter((p) => typeof p === 'string').join('\n');
}

export function buildMessages(character, history, { userName, nsfwAllowed, maxHistory }) {
  const trimmed = history
    .filter((m) => (m.role === 'user' || m.role === 'assistant') && typeof m.content === 'string' && m.content.trim())
    .slice(-maxHistory)
    .map((m) => ({ role: m.role, content: m.content.slice(0, 4000) }));

  const messages = [{ role: 'system', content: buildSystemPrompt(character, { userName, nsfwAllowed }) }];
  if (character.greeting && (trimmed.length === 0 || trimmed[0].role !== 'assistant')) {
    messages.push({ role: 'assistant', content: character.greeting });
  }
  return messages.concat(trimmed);
}
