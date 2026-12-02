import { useState } from 'react';
import { KeyRound } from 'lucide-react';
import { useAuth } from '@/contexts/AuthContext';
import { supabase } from '@/lib/supabase';
import { toast } from '@/lib/toast';
import { ActionButton } from '@/seed/ui/action-button';
import { TextField, TextFieldInput } from '@/seed/ui/text-field';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';

const MIN_LENGTH = 6; // 가입 화면과 같은 기준

/**
 * 로그인한 사람이 자기 비밀번호를 바꾼다.
 * 앱에 메일 발송이 없어서, 비밀번호를 잊으면 운영자가 임시 비밀번호를 걸어 주고 여기서 바꾸게 한다.
 * 열린 휴대폰으로 남이 바꾸지 못하도록 지금 비밀번호를 먼저 확인한다.
 */
export default function ChangePasswordCard() {
  const { user } = useAuth();
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [confirm, setConfirm] = useState('');
  const [saving, setSaving] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!user?.email || saving) return;
    if (next.length < MIN_LENGTH) {
      toast.error(`새 비밀번호는 ${MIN_LENGTH}자 이상으로 정해 주세요`);
      return;
    }
    if (next !== confirm) {
      toast.error('새 비밀번호 두 칸이 서로 달라요');
      return;
    }
    if (next === current) {
      toast.error('지금 비밀번호와 다르게 정해 주세요');
      return;
    }

    setSaving(true);
    const { error: checkError } = await supabase.auth.signInWithPassword({ email: user.email, password: current });
    if (checkError) {
      // 시도 횟수 제한·네트워크 오류까지 '틀렸다'고 하면 맞는 비밀번호를 계속 다시 치게 된다
      toast.error(
        checkError.code === 'invalid_credentials'
          ? '지금 비밀번호가 맞지 않아요'
          : '확인하지 못했어요. 잠시 후 다시 시도해 주세요',
      );
      setSaving(false);
      return;
    }

    const { error } = await supabase.auth.updateUser({ password: next });
    if (error) {
      toast.error(
        error.code === 'same_password'
          ? '지금 비밀번호와 다르게 정해 주세요'
          : error.code === 'weak_password'
            ? '더 어려운 비밀번호로 정해 주세요'
            : '비밀번호를 바꾸지 못했어요. 잠시 후 다시 시도해 주세요',
      );
    } else {
      // 임시 비밀번호 시절에 다른 기기에서 열린 로그인은 끊는다. 지금 기기는 그대로 둔다.
      await supabase.auth.signOut({ scope: 'others' });
      setCurrent('');
      setNext('');
      setConfirm('');
      toast.success('비밀번호를 바꿨어요. 다음 로그인부터 새 비밀번호를 쓰면 돼요');
    }
    setSaving(false);
  };

  return (
    <Card className="border-stroke-neutral-subtle">
      <CardHeader>
        <CardTitle className="text-t5 flex items-center gap-2">
          <KeyRound className="w-4 h-4 text-fg-brand" />
          비밀번호 바꾸기
        </CardTitle>
        <CardDescription>임시 비밀번호를 받았다면 여기서 내 비밀번호로 바꿔 주세요.</CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={submit} className="flex flex-col gap-x3">
          {/* 비밀번호 관리자가 어느 계정의 비밀번호인지 알 수 있게 이메일을 같이 둔다 */}
          {/* display:none인 칸은 비밀번호 관리자가 건너뛰는 경우가 있어 화면에서만 숨긴다 */}
          <input
            type="email"
            name="email"
            autoComplete="username"
            value={user?.email ?? ''}
            readOnly
            tabIndex={-1}
            aria-hidden="true"
            className="sr-only"
          />
          <TextField label="지금 비밀번호" value={current} onValueChange={(d) => setCurrent(d.value)} required>
            <TextFieldInput type="password" autoComplete="current-password" />
          </TextField>
          <TextField
            label="새 비밀번호"
            description={`${MIN_LENGTH}자 이상으로 정해 주세요`}
            value={next}
            onValueChange={(d) => setNext(d.value)}
            required
          >
            <TextFieldInput type="password" autoComplete="new-password" minLength={MIN_LENGTH} />
          </TextField>
          <TextField label="새 비밀번호 확인" value={confirm} onValueChange={(d) => setConfirm(d.value)} required>
            <TextFieldInput type="password" autoComplete="new-password" minLength={MIN_LENGTH} />
          </TextField>
          <ActionButton type="submit" variant="brandSolid" loading={saving} disabled={saving} className="mt-x1">
            비밀번호 바꾸기
          </ActionButton>
        </form>
      </CardContent>
    </Card>
  );
}
