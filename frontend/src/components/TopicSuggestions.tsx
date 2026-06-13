import { Flame } from 'lucide-react';
import type { TopicSuggestion } from '../types';

interface TopicSuggestionsProps {
  topics: TopicSuggestion[];
  onApplyTopic: (topic: TopicSuggestion) => void;
}

export function TopicSuggestions({ topics, onApplyTopic }: TopicSuggestionsProps) {
  return (
    <div className="topic-suggestions">
      {topics.map((topic) => (
        <button key={topic.id} className="topic-card" onClick={() => onApplyTopic(topic)}>
          <div className="topic-card-top">
            <span>
              <Flame size={13} />
              {topic.score}
            </span>
            <div className="topic-card-badges">
              <strong>{topic.platform}</strong>
              {topic.source === 'local-fallback' ? <em>本地兜底</em> : null}
            </div>
          </div>
          <h3>{topic.title}</h3>
          <p>{topic.angle}</p>
          <div className="tag-line">
            {topic.keywords.slice(0, 3).map((keyword) => (
              <span key={keyword}>#{keyword}</span>
            ))}
          </div>
        </button>
      ))}
    </div>
  );
}
