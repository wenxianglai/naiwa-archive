// 接口回答了什么：图片、头像，或者每个名字有几张图片。
import { LibraryCover } from '../../components/LibraryCover';
import type { FoundPage, OfficialAvatar, User } from '../../data/api';
import { avatarOf, imageOf } from '../../data/api';
import { nameWith, pictureWith } from '../../data/library';
import { count } from '../../format';
import type { Call } from './calls';
import type { KeptAnswer } from './useCalls';

interface CallAnswerProps {
  readonly call: Call;
  readonly answer: KeptAnswer;
}

export function CallAnswer({ call, answer: { body, asked } }: CallAnswerProps) {
  switch (call.shows) {
    case 'words':
      return <p>{(body as { data: string[] }).data.join(' · ') || '没有匹配的提示词'}</p>;
    case 'pictures':
      return (
        <div className="got">
          {(body as FoundPage).data.slice(0, 8).map(({ id }) => (
            <LibraryCover key={id} picture={id} alt={nameWith(id)} title={nameWith(id)} />
          ))}
        </div>
      );
    case 'picture': {
      const picture = pictureWith(asked.picture);
      const size = call.id === 'image' ? asked.size : 320;
      return (
        <div className="got">
          {size === 'original' && picture && picture.media_type !== 'gif' ? (
            <img src={imageOf(asked.picture, size, picture.digest)} alt={nameWith(asked.picture)} />
          ) : (
            <LibraryCover picture={picture ?? asked.picture} size={size === 640 ? 640 : 320} alt={nameWith(asked.picture)} />
          )}
        </div>
      );
    }
    case 'faces':
      return (
        <div className="got">
          {(body as { data: readonly OfficialAvatar[] }).data.slice(0, 8).map(({ id, name }) => (
            <img key={id} src={avatarOf(id)} alt={name} title={name} />
          ))}
        </div>
      );
    case 'face': {
      const face = call.id === 'avatar' ? asked.avatar : (body as { data: User }).data.avatar_id;
      return face === null ? null : (
        <div className="got">
          <img src={avatarOf(face)} alt="头像" />
        </div>
      );
    }
    case 'counts':
      return <Counts names={(body as { data: readonly NameCount[] }).data.slice(0, 8)} />;
  }
  return null;
}

interface NameCount {
  readonly name: string;
  readonly count: number;
}

function Counts({ names }: { names: readonly NameCount[] }) {
  return (
    <ul className="counts">
      {names.map(({ name, count: pictures }) => (
        <li key={name}>
          <span>{name}</span>
          <span className="bar">
            <i style={{ width: `${(pictures / names[0].count) * 78}%` }} />
            {count(pictures)}
          </span>
        </li>
      ))}
    </ul>
  );
}
