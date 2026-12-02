import { useEffect, useState, useRef } from 'react';
import { useAuth } from '@/contexts/AuthContext';
import { supabase } from '@/lib/supabase';
import { ActionButton } from '@/seed/ui/action-button';
import { TextField, TextFieldInput } from '@/seed/ui/text-field';
import { Label } from '@/components/ui/label';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent,
  AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle, AlertDialogTrigger,
} from '@/components/ui/alert-dialog';
import { ArrowLeft, Camera, Trash2, X, BellRing } from 'lucide-react';
import { Link, useNavigate } from 'react-router-dom';
import { toast } from '@/lib/toast';
import { defaultAvatar } from '@/lib/avatar';
import { AvatarIcon } from '@/components/illustrations/RewardIcon';
import BottomNav from '@/components/BottomNav';
import MyTasksByOffice from '@/components/MyTasksByOffice';
import GrapeBoard from '@/components/GrapeBoard';
import { useOffice } from '@/contexts/OfficeContext';
import { randomNickname, normalizeNickname } from '@/lib/nickname';
import RetroSettingsDialog from '@/components/retro/RetroSettingsDialog';
import MyFeedback from '@/components/feedback/MyFeedback';
import ChangePasswordCard from '@/components/ChangePasswordCard';
import { describePrefs, nextDeliveryLabel, readRetroPrefs } from '@/lib/retro';

import { Icon } from '@seed-design/react';
/** 내 사진 폴더를 비운다(keep으로 준 파일은 남긴다). 다 지웠으면 true */
async function removeAvatarFiles(userId: string, keep?: string): Promise<boolean> {
  const { data: files, error } = await supabase.storage.from('avatars').list(userId);
  if (error) return false;
  const targets = (files || []).map(f => `${userId}/${f.name}`).filter(p => p !== keep);
  if (!targets.length) return true;
  const { error: removeError } = await supabase.storage.from('avatars').remove(targets);
  return !removeError;
}

export default function Profile() {
  const [retroSettingsOpen, setRetroSettingsOpen] = useState(false);
  const { user, profile, refreshProfile, signOut } = useAuth();
  const { office, members, setMyOfficeNickname } = useOffice();
  const navigate = useNavigate();
  const [nickname, setNickname] = useState(profile?.nickname || '');

  // 이 오피스에서 쓰는 이름. 비우면 프로필 이름으로 되돌아간다.
  const myMember = members.find(m => m.user_id === user?.id);
  const [officeNickname, setOfficeNickname] = useState('');
  const [officeNameSaving, setOfficeNameSaving] = useState(false);
  useEffect(() => {
    // 멤버 목록의 이름은 방별 이름이 있으면 그것, 없으면 프로필 이름이다.
    // 프로필 이름과 같으면 방별 이름을 따로 안 쓰는 상태로 본다.
    const shown = myMember?.nickname || '';
    setOfficeNickname(shown && shown !== profile?.nickname ? shown : '');
  }, [myMember?.nickname, profile?.nickname]);

  // 프로필은 마운트 뒤에 비동기로 도착한다. useState 초기값만 쓰면 주소로 바로 들어왔을 때
  // 입력칸이 빈 채로 남는다. 사용자가 고쳐 둔 값은 덮지 않도록 프로필이 바뀔 때만 맞춘다.
  useEffect(() => {
    if (profile?.nickname) setNickname(profile.nickname);
  }, [profile?.nickname]);
  const [workStart, setWorkStart] = useState(profile?.work_start?.slice(0, 5) || '');
  const [savingTime, setSavingTime] = useState(false);
  const [saving, setSaving] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [isAdmin, setIsAdmin] = useState(false);

  // 운영자에게만 대시보드 바로가기 (019를 아직 안 돌렸으면 함수가 없어서 조용히 숨김)
  useEffect(() => {
    if (!user) return;
    supabase.rpc('is_app_admin').then(({ data }) => setIsAdmin(data === true));
  }, [user]);
  const fileRef = useRef<HTMLInputElement>(null);

  const handleAvatarUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file || !user) return;
    if (file.size > 5 * 1024 * 1024 || !/^image\/(jpeg|png|webp|gif)$/.test(file.type)) {
      toast.error('5MB 이하의 JPG·PNG·WebP·GIF만 올릴 수 있어요');
      return;
    }
    setUploading(true);
    const ext = file.name.split('.').pop() || 'jpg';
    const path = `${user.id}/avatar-${Date.now()}.${ext}`;
    const { error: uploadError } = await supabase.storage.from('avatars').upload(path, file, { upsert: true });
    if (uploadError) {
      toast.error('사진을 올리지 못했어요. 잠시 후 다시 시도해 주세요');
      setUploading(false);
      return;
    }
    const { data: { publicUrl } } = supabase.storage.from('avatars').getPublicUrl(path);
    const { error } = await supabase.from('profiles').update({ avatar_url: publicUrl }).eq('id', user.id);
    if (error) {
      toast.error('사진을 바꾸지 못했어요. 잠시 후 다시 시도해 주세요');
    } else {
      // 이전 사진 파일은 치운다. 올릴 때마다 새 이름으로 저장돼서 폴더에 쌓이기만 했다.
      await removeAvatarFiles(user.id, path);
      await refreshProfile();
      toast.success('프로필 사진이 변경되었어요');
    }
    setUploading(false);
  };

  const handleAvatarRemove = async () => {
    if (!user) return;
    const { error } = await supabase.from('profiles').update({ avatar_url: null }).eq('id', user.id);
    if (error) {
      toast.error('사진을 지우지 못했어요. 잠시 후 다시 시도해 주세요');
      return;
    }
    // 저장소에 남은 이전 사진 파일도 정리
    await removeAvatarFiles(user.id);
    await refreshProfile();
    toast.success('기본 이미지로 변경되었어요');
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!user || !nickname.trim()) return;
    setSaving(true);
    const { error } = await supabase.from('profiles').update({ nickname: nickname.trim() }).eq('id', user.id);
    if (error) {
      toast.error('저장하지 못했어요. 잠시 후 다시 시도해 주세요');
    } else {
      await refreshProfile();
      toast.success('닉네임이 변경되었어요');
    }
    setSaving(false);
  };

  const handleSaveWorkStart = async () => {
    if (!user) return;
    setSavingTime(true);
    const { error } = await supabase
      .from('profiles')
      .update({ work_start: workStart || null })
      .eq('id', user.id);
    if (error) {
      toast.error('저장하지 못했어요. 잠시 후 다시 시도해 주세요');
    } else {
      await refreshProfile();
      toast.success(workStart ? `${workStart}까지 출근 안 하면 알려드릴게요` : '근무 시간 알림을 껐어요');
    }
    setSavingTime(false);
  };

  const handleDeleteAccount = async () => {
    setDeleting(true);
    // 계정을 지워도 저장소의 사진 파일은 따라 지워지지 않고, 사진 주소는 로그인 없이 열린다.
    // 계정이 사라지면 내 폴더를 지울 권한도 없어지므로 먼저 지운다.
    if (user && !(await removeAvatarFiles(user.id))) {
      toast.error('사진을 지우지 못해서 계정 삭제를 멈췄어요. 잠시 후 다시 시도해 주세요');
      setDeleting(false);
      return;
    }
    const { error } = await supabase.rpc('delete_my_account');
    if (error) {
      toast.error('계정 삭제에 실패했어요. 잠시 후 다시 시도해 주세요');
      setDeleting(false);
      return;
    }
    await signOut();
    toast.success('계정을 지웠어요. 그동안 함께해 줘서 고마웠어요');
    navigate('/');
  };

  return (
    <div className="min-h-screen bg-background">
      <header className="glass sticky top-0 z-10 border-b border-stroke-neutral-subtle">
        <div className="max-w-lg mx-auto px-4 py-3 flex items-center gap-2">
          <ActionButton variant="ghost" layout="iconOnly" aria-label="홈으로" onClick={() => navigate('/')}>
              <Icon svg={<ArrowLeft className="w-4 h-4" />} />
            </ActionButton>
          <h1 className="font-bold text-fg-neutral">내 계정</h1>
        </div>
      </header>

      <main className="max-w-lg mx-auto px-4 py-6 pb-24 space-y-4">
        <Card className="border-stroke-neutral-subtle">
          <CardHeader>
            <CardTitle className="text-t5">프로필</CardTitle>
            <CardDescription>{user?.email}</CardDescription>
          </CardHeader>
          <CardContent className="space-y-5">
            {/* 프로필 사진 */}
            <div className="flex items-center gap-4">
              <div className="relative">
                <div className="w-20 h-20 rounded-full bg-bg-brand-weak flex items-center justify-center text-t11 overflow-hidden">
                  {profile?.avatar_url ? (
                    <img src={profile.avatar_url} alt="" className="w-20 h-20 object-cover" />
                  ) : (
                    <AvatarIcon name={defaultAvatar(profile?.nickname)} className="w-x10 h-x10" />
                  )}
                </div>
                <button
                  type="button"
                  onClick={() => fileRef.current?.click()}
                  disabled={uploading}
                  className="absolute -bottom-1 -right-1 w-8 h-8 bg-bg-brand-solid hover:bg-bg-brand-solid-pressed text-white rounded-full flex items-center justify-center shadow"
                  title="사진 변경"
                >
                  <Camera className="w-4 h-4" />
                </button>
                <input ref={fileRef} type="file" accept="image/*" className="hidden" onChange={handleAvatarUpload} />
              </div>
              <div className="space-y-1.5">
                <p className="text-t4 text-fg-neutral-muted">
                  {uploading ? '업로드 중...' : '카메라 버튼을 눌러 사진을 변경하세요 (5MB 이하)'}
                </p>
                {profile?.avatar_url && (
                  <ActionButton type="button" variant="ghost" size="small" onClick={handleAvatarRemove} className="text-fg-neutral-muted hover:text-fg-critical-contrast h-7 px-2">
                    <X className="w-3.5 h-3.5 mr-1" />
                    사진 삭제 (기본 이미지로)
                  </ActionButton>
                )}
              </div>
            </div>

            {/* 닉네임 */}
            <form onSubmit={handleSave} className="space-y-2">
              <div className="flex gap-2 items-end">
                <TextField label="닉네임" className="flex-1" value={nickname} onValueChange={(d) => setNickname(d.value)} required>
<TextFieldInput id="nickname" maxLength={20} />
</TextField>
                <ActionButton variant="brandSolid" type="submit" disabled={saving || nickname.trim() === profile?.nickname} >
                  {saving ? '저장 중...' : '저장'}
                </ActionButton>
              </div>
            </form>
          </CardContent>
        </Card>

        {/* 이 오피스에서 쓰는 이름 */}
        {office && (
          <Card>
            <CardHeader className="pb-2">
              <CardTitle className="text-t5">{office.name}에서 쓰는 이름</CardTitle>
              <CardDescription>
                이름은 오피스마다 따로예요. 비우면 프로필 이름({profile?.nickname})으로 보여요.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <div className="flex gap-x2 items-end">
                <TextField
                  label="이 오피스 이름"
                  className="flex-1"
                  value={officeNickname}
                  onValueChange={(d) => setOfficeNickname(d.value)}
                >
                  <TextFieldInput id="office-nickname" maxLength={20} placeholder={profile?.nickname || ''} />
                </TextField>
                <ActionButton
                  variant="neutralOutline"
                  onClick={() => setOfficeNickname(randomNickname())}
                  disabled={officeNameSaving}
                >
                  랜덤
                </ActionButton>
                <ActionButton
                  variant="brandSolid"
                  loading={officeNameSaving}
                  disabled={officeNameSaving}
                  onClick={async () => {
                    setOfficeNameSaving(true);
                    const { error } = await setMyOfficeNickname(normalizeNickname(officeNickname));
                    if (error) toast.error(error);
                    else toast.success('이 오피스에서 쓰는 이름을 바꿨어요');
                    setOfficeNameSaving(false);
                  }}
                >
                  저장
                </ActionButton>
              </div>
            </CardContent>
          </Card>
        )}

        {/* 공략집 바로가기 */}
        <button
          onClick={() => navigate('/guide')}
          className="w-full flex items-center gap-3 bg-bg-brand-weak border border-stroke-brand-weak rounded-xl px-4 py-3 hover:bg-bg-brand-weak-pressed transition-colors"
        >
          <span className="text-t9">📖</span>
          <span className="text-left flex-1">
            <p className="text-t4 font-semibold text-fg-neutral">200% 활용 공략집</p>
            <p className="text-t2 text-fg-neutral-muted">고인물 팁 모음 + 아이폰 앱으로 설치하는 법</p>
          </span>
        </button>

        {isAdmin && (
          <button
            onClick={() => navigate('/admin')}
            className="w-full flex items-center gap-3 bg-bg-layer-default border border-stroke-neutral-subtle rounded-xl px-4 py-3 hover:bg-bg-neutral-muted transition-colors"
          >
            <span className="text-t9">📊</span>
            <span className="text-left flex-1">
              <p className="text-t4 font-semibold text-fg-neutral">운영 대시보드</p>
              <p className="text-t2 text-fg-neutral-muted">방문자·이용 시간·기능별 사용·유지율 (운영자만 보여요)</p>
            </span>
          </button>
        )}

        {/* 의견·문의 — 보내기와 운영자 답변 */}
        <MyFeedback />

        {/* 주간 회고 · 진열장 */}
        <Card className="border-stroke-neutral-subtle">
          <CardHeader>
            <CardTitle className="text-t5 flex items-center gap-2">📬 주간 회고 · 🏆 진열장</CardTitle>
            <CardDescription>
              {describePrefs(readRetroPrefs(profile))}에 한 주 기록과 상장이 도착해요. 다음 도착: {nextDeliveryLabel(readRetroPrefs(profile))}
            </CardDescription>
          </CardHeader>
          <CardContent className="grid grid-cols-3 gap-2">
            <ActionButton variant="neutralOutline" size="small" onClick={() => setRetroSettingsOpen(true)}>시간 바꾸기</ActionButton>
            <ActionButton variant="neutralOutline" size="small" onClick={() => navigate('/retro')}>회고 보기</ActionButton>
            <ActionButton variant="brandSolid" size="small" onClick={() => navigate('/trophies')}>진열장</ActionButton>
          </CardContent>
        </Card>
        <RetroSettingsDialog open={retroSettingsOpen} onClose={() => setRetroSettingsOpen(false)} />

        {/* 포도 스티커판 */}
        <GrapeBoard />

        {/* 오피스별 내 할 일 */}
        <MyTasksByOffice />

        {/* 근무 시간 알림 */}
        <Card className="border-stroke-neutral-subtle">
          <CardHeader>
            <CardTitle className="text-t5 flex items-center gap-2">
              <BellRing className="w-4 h-4 text-fg-brand" />
              근무 시간 알림
            </CardTitle>
            <CardDescription>
              설정한 시간이 지나도 출근 안 하면 "오늘 일 안 하나요? 👀" 알림을 보내드려요. 비우고 저장하면 꺼져요.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <div className="flex gap-2">
              <TextField value={workStart} onValueChange={(d) => setWorkStart(d.value)} className="flex-1">
<TextFieldInput type="time" />
</TextField>
              <ActionButton variant="brandSolid" onClick={handleSaveWorkStart} disabled={savingTime} >
                {savingTime ? '저장 중...' : '저장'}
              </ActionButton>
            </div>
          </CardContent>
        </Card>

        <ChangePasswordCard />

        {/* 계정 삭제 */}
        <Card className="border-stroke-critical-weak">
          <CardHeader>
            <CardTitle className="text-t5 text-fg-critical-contrast">계정 삭제</CardTitle>
            <CardDescription>
              프로필, 출퇴근 기록, 할 일, 집중 기록이 모두 삭제되며 되돌릴 수 없어요.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <AlertDialog>
              <AlertDialogTrigger asChild>
                <ActionButton variant="neutralOutline" className="text-fg-critical-contrast">
                  <Trash2 className="w-4 h-4 mr-1" />
                  계정 삭제하기
                </ActionButton>
              </AlertDialogTrigger>
              <AlertDialogContent>
                <AlertDialogHeader>
                  <AlertDialogTitle>정말 계정을 삭제할까요?</AlertDialogTitle>
                  <AlertDialogDescription>
                    모든 기록이 즉시 삭제되고 되돌릴 수 없습니다.
                  </AlertDialogDescription>
                </AlertDialogHeader>
                <AlertDialogFooter>
                  <AlertDialogCancel>취소</AlertDialogCancel>
                  <AlertDialogAction onClick={handleDeleteAccount} disabled={deleting} className="bg-bg-critical-solid hover:bg-bg-critical-solid-pressed">
                    {deleting ? '삭제 중...' : '삭제'}
                  </AlertDialogAction>
                </AlertDialogFooter>
              </AlertDialogContent>
            </AlertDialog>
          </CardContent>
        </Card>
        <p className="text-center text-t2 text-fg-neutral-muted">
          <Link to="/terms" className="underline underline-offset-2">이용약관</Link>
          <span aria-hidden="true"> · </span>
          <Link to="/privacy" className="underline underline-offset-2">개인정보 처리방침</Link>
        </p>
      </main>
      <BottomNav />
    </div>
  );
}
