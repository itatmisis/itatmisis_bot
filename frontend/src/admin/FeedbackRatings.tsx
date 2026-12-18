import type { UserFeedback } from "../types";

export function FeedbackRatings({ item }: { item: UserFeedback }) {
  if (item.overall_rating == null) return null;
  return <p>Мероприятие в целом: {item.overall_rating}/5 · Организация: {item.organization_rating}/5 · Полезность содержания: {item.usefulness_rating}/5{item.recommendation_rating != null && <> · Рекомендация: {item.recommendation_rating}/10</>}</p>;
}

