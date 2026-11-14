import { Link } from 'react-router-dom';
import type { ChatSpace } from '../api';
import { ChatTag, LockIcon } from './ChatTag';

interface FeedTabsProps {
  chats: ChatSpace[];
  /** Какая вкладка сейчас активна: 'all' для ленты, 'chats' для «Моих» */
  active: 'all' | 'chats';
}

export function FeedTabs({ chats, active }: FeedTabsProps) {
  return (
    <nav aria-label="Разделы лент" className="feed-chats">
      <Link 
        to="/" 
        className={`chat-tag is-on-bg ${active === 'all' ? 'is-active' : ''}`} 
        aria-current={active === 'all' ? 'page' : undefined}
      >
        <span className="chat-tag-title">Все</span>
      </Link>
      
      <Link 
        to="/?scope=chats" 
        className={`chat-tag is-on-bg ${active === 'chats' ? 'is-active' : ''}`} 
        aria-current={active === 'chats' ? 'page' : undefined}
      >
        <LockIcon size={14} />
        <span className="chat-tag-title">Мои</span>
      </Link>
      
      {chats.map((c) => (
        <ChatTag key={c.code} chat={c} className="is-on-bg" />
      ))}
    </nav>
  );
}