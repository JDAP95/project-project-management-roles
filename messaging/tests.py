import json
from datetime import timedelta, date
from unittest.mock import patch

from django.contrib import admin
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.http import Http404
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from assignments.models import Assignment
from assignments.services import create_assignment
from projects.models import Project
from projects.services import create_project
from roles.models import Role
from users.models import User
from users.services import change_user_status

from .models import Chat, Message, MessageRead
from .forms import PrivateChatForm, MessageForm, ChatReadReceiptForm
from .services import (get_or_create_public_chat, create_private_chat, send_message,
                       get_unread_messages, mark_message_as_read, mark_chat_as_read)
from .views import (ChatList, ChatDetail, ChatPrivateCreate, ChatMarkAsRead,
                    MessagingPersistenceMixin)
from .admin import ChatAdmin, MessageAdmin, MessageReadAdmin

from django import forms as coverage_forms
from django.core.exceptions import NON_FIELD_ERRORS


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class MessagingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(username='msg_admin', email='msg_admin@example.com', password='MessageTestPassword123!', account_type=User.AccountType.MANAGER)
        for name in ('manager', 'external_manager'):
            setattr(cls, name, User.objects.create_user(username=name, email=f'{name}@example.com', password='MessageTestPassword123!', account_type=User.AccountType.MANAGER))
        for name, owner in (('member', cls.manager), ('other_member', cls.manager), ('inactive_member', cls.manager), ('external_member', cls.external_manager)):
            setattr(cls, name, User.objects.create_user(username=name, email=f'{name}@example.com', password='MessageTestPassword123!', account_type=User.AccountType.MEMBER, created_by=owner))
        cls.role = Role.objects.create(code='MSG_DEV', name='Messaging Developer', is_active=True)
        for name, owner in (('project', cls.manager), ('external_project', cls.external_manager)):
            setattr(cls, name, create_project(project=Project(name=name, start_date=timezone.localdate(), estimated_hours=100), user=owner))
        for member in (cls.member, cls.other_member, cls.inactive_member):
            create_assignment(user=member, project=cls.project, role=cls.role)
        create_assignment(user=cls.external_member, project=cls.external_project, role=cls.role)
        cls.inactive_member = change_user_status(actor=cls.manager, user_id=cls.inactive_member.pk, is_active=False)
        cls.public = get_or_create_public_chat(cls.project)
        cls.external_chat = get_or_create_public_chat(cls.external_project)
        cls.private = create_private_chat(cls.manager, cls.project, [cls.member], 'Private')
        cls.message = send_message(cls.manager, cls.public, 'Public message')
        cls.own_message = send_message(cls.member, cls.public, 'Own message')
        cls.private_message = send_message(cls.manager, cls.private, 'Private message')
        cls.external_message = send_message(cls.external_manager, cls.external_chat, 'External message')
        cls.private_receipt = mark_message_as_read(cls.member, cls.private_message)

    def request(self, actor, method='GET', data=None):
        request = getattr(RequestFactory(), method.lower())('/', data=data or {})
        request.user = actor
        return request

    def model_error(self, obj, field):
        with self.assertRaises(ValidationError) as error:
            obj.full_clean()
        self.assertIn(field, error.exception.message_dict)

    def revoke(self, actor):
        for active in (False, True):
            change_user_status(actor=self.manager, user_id=actor.pk, is_active=active)

    # CHAT MODEL
    def test_chat_normalization(self):
        chat = Chat(project=self.project, is_private=True, name='  Name  ')
        chat.full_clean()
        self.assertEqual(chat.name, 'Name')

    def test_chat_blank_name(self):
        Chat(project=self.project, is_private=True, name='').full_clean()

    def test_chat_invalid_project(self):
        self.model_error(Chat(project_id=999999, is_private=True), 'project')

    def test_chat_name_limit(self):
        self.model_error(Chat(project=self.project, is_private=True, name='x'*256), 'name')

    def test_chat_immutable_fields(self):
        for field, value in (('project', self.external_project), ('is_private', False)):
            with self.subTest(field=field):
                chat = Chat.objects.get(pk=self.private.pk)
                setattr(chat, field, value)
                self.model_error(chat, field)

    def test_chat_name_edit_validation(self):
        self.private.name = 'Renamed'
        self.private.full_clean()

    def test_public_chat_delete_protected(self):
        with self.assertRaises(ValidationError):
            self.public.delete()
        self.assertTrue(Chat.objects.filter(pk=self.public.pk).exists())

    def test_private_chat_delete_cascades(self):
        message_id, receipt_id = self.private_message.pk, self.private_receipt.pk
        self.private.delete()
        self.assertFalse(Message.objects.filter(pk=message_id).exists())
        self.assertFalse(MessageRead.objects.filter(pk=receipt_id).exists())

    # MESSAGE MODEL
    def test_message_normalization_and_boundary(self):
        for content in ('  Hola\n世界  ', 'x'*4999, 'x'*5000):
            with self.subTest(length=len(content)):
                message = Message(chat=self.public, sender=self.member, content=content)
                message.full_clean()
                self.assertEqual(message.content, content.strip())

    def test_message_invalid_content(self):
        for content in ('', ' \n\t ', 'x'*5001):
            with self.subTest(length=len(content)):
                self.model_error(Message(chat=self.public, sender=self.member, content=content), 'content')

    def test_message_invalid_relations(self):
        self.model_error(Message(chat_id=999999, sender=self.member, content='Hi'), 'chat')
        self.model_error(Message(chat=self.public, sender_id=999999, content='Hi'), 'sender')

    def test_message_unauthorized_sender(self):
        for chat, user in ((self.public, self.external_member), (self.public, self.inactive_member), (self.private, self.admin), (self.private, self.other_member)):
            with self.subTest(user=user.pk, chat=chat.pk):
                self.model_error(Message(chat=chat, sender=user, content='Hi'), 'sender')

    def test_message_immutable_fields(self):
        for field, value in (('chat', self.private), ('sender', self.member), ('content', 'Changed'), ('timestamp', timezone.now()+timedelta(days=1))):
            with self.subTest(field=field):
                message = Message.objects.get(pk=self.message.pk)
                setattr(message, field, value)
                self.model_error(message, field)

    def test_message_ordering_and_index(self):
        self.assertEqual(tuple(Message._meta.ordering), ('timestamp', 'pk'))
        self.assertTrue(any(i.name == 'msg_chat_timestamp_idx' and i.fields == ['chat', 'timestamp'] for i in Message._meta.indexes))

    # READ RECEIPT MODEL
    def test_receipt_valid(self):
        MessageRead(message=self.message, user=self.member).full_clean()

    def test_receipt_invalid_reader(self):
        for message, user in ((self.message, self.manager), (self.message, self.inactive_member), (self.message, self.external_member), (self.private_message, self.admin)):
            with self.subTest(user=user.pk):
                self.model_error(MessageRead(message=message, user=user), 'user')

    def test_receipt_invalid_relations(self):
        self.model_error(MessageRead(message_id=999999, user=self.member), 'message')
        self.model_error(MessageRead(message=self.message, user_id=999999), 'user')

    def test_receipt_immutable_fields(self):
        for field, value in (('message', self.message), ('user', self.other_member), ('read_at', timezone.now()+timedelta(days=1))):
            with self.subTest(field=field):
                receipt = MessageRead.objects.get(pk=self.private_receipt.pk)
                setattr(receipt, field, value)
                self.model_error(receipt, field)

    # DATABASE CONSTRAINTS
    def test_db_unique_public_chat(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Chat.objects.create(project=self.project, is_private=False)

    def test_db_chat_name_normalized(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Chat.objects.filter(pk=self.private.pk).update(name=' padded ')

    def test_db_message_content_constraints(self):
        for content in ('', ' padded ', 'x'*5001):
            with self.subTest(length=len(content)):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    Message.objects.filter(pk=self.message.pk).update(content=content)

    def test_db_unique_receipt(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            MessageRead.objects.create(message=self.private_message, user=self.member)

    # SERVICES
    def test_public_chat_idempotent(self):
        self.assertEqual(get_or_create_public_chat(self.project).pk, self.public.pk)
        self.assertEqual(Chat.objects.filter(project=self.project, is_private=False).count(), 1)

    def test_public_chat_rejects_explicit_participants(self):
        self.public.participants.add(self.member)
        with self.assertRaises(ValidationError):
            get_or_create_public_chat(self.project)

    def test_public_chat_invalid_project(self):
        with self.assertRaises(ValidationError):
            get_or_create_public_chat(Project())

    def test_private_chat_creation(self):
        for actor in (self.manager, self.member, self.admin):
            with self.subTest(actor=actor.pk):
                chat = create_private_chat(actor, self.project, [self.other_member, self.other_member, actor], '  Name  ')
                self.assertTrue(chat.is_private)
                self.assertEqual(chat.name, 'Name')
                self.assertEqual(set(chat.participants.values_list('pk', flat=True)), {actor.pk, self.other_member.pk})

    def test_private_chat_invalid_participants(self):
        for participants in (None, [], [self.manager], [self.external_member], [self.inactive_member], [self.member.pk], [User()]):
            with self.subTest(participants=participants):
                with self.assertRaises(ValidationError):
                    create_private_chat(self.manager, self.project, participants)

    def test_private_chat_invalid_name(self):
        for name in (123, 'x'*256):
            with self.subTest(name=name):
                with self.assertRaises(ValidationError):
                    create_private_chat(self.manager, self.project, [self.member], name)

    def test_private_chat_unauthorized(self):
        for actor in (self.external_member, self.inactive_member, AnonymousUser()):
            with self.subTest(actor=actor):
                with self.assertRaises(PermissionDenied):
                    create_private_chat(actor, self.project, [self.member])

    def test_private_chat_rollback(self):
        count = Chat.objects.count()
        with patch.object(type(self.private.participants), 'set', side_effect=IntegrityError('test conflict')):
            with self.assertRaises(IntegrityError):
                create_private_chat(self.manager, self.project, [self.member])
        self.assertEqual(Chat.objects.count(), count)

    def test_send_message_normalizes(self):
        message = send_message(self.member, self.private, '  Hello  ')
        self.assertEqual((message.content, message.sender_id, message.chat_id), ('Hello', self.member.pk, self.private.pk))

    def test_send_message_invalid_content(self):
        for content in (None, 123, '', '  ', 'x'*5001):
            with self.subTest(content=content):
                with self.assertRaises(ValidationError):
                    send_message(self.member, self.public, content)

    def test_send_message_denied(self):
        for actor in (self.admin, self.other_member, self.external_member, self.inactive_member):
            with self.subTest(actor=actor.pk):
                with self.assertRaises(PermissionDenied):
                    send_message(actor, self.private, 'Forbidden')

    def test_unread_messages_scope(self):
        self.assertEqual(set(get_unread_messages(self.member).values_list('pk', flat=True)), {self.message.pk})
        self.assertFalse(get_unread_messages(self.member, self.external_chat).exists())
        self.assertFalse(get_unread_messages(self.inactive_member).exists())
        self.assertFalse(get_unread_messages(AnonymousUser()).exists())

    def test_individual_receipt_idempotent(self):
        first = mark_message_as_read(self.member, self.message)
        second = mark_message_as_read(self.member, self.message)
        self.assertEqual(first.pk, second.pk)
        self.assertGreaterEqual(first.read_at, self.message.timestamp)
        self.assertFalse(get_unread_messages(self.member).exists())

    def test_individual_receipt_own_message(self):
        self.assertIsNone(mark_message_as_read(self.member, self.own_message))
        self.assertFalse(MessageRead.objects.filter(message=self.own_message, user=self.member).exists())

    def test_individual_receipt_denied(self):
        with self.assertRaises(PermissionDenied):
            mark_message_as_read(self.admin, self.private_message)

    def test_future_message_read_denied(self):
        Message.objects.filter(pk=self.message.pk).update(timestamp=timezone.now()+timedelta(days=1))
        with self.assertRaises(ValidationError):
            mark_message_as_read(self.member, self.message)
        with self.assertRaises(ValidationError):
            mark_chat_as_read(self.member, self.public, message_ids=[self.message.pk])
        self.assertFalse(MessageRead.objects.filter(message=self.message, user=self.member).exists())

    def test_bulk_receipts_scope_and_idempotency(self):
        ids = [self.message.pk, self.message.pk, self.own_message.pk, self.external_message.pk, self.private_message.pk]
        for _ in range(2):
            mark_chat_as_read(self.member, self.public, message_ids=ids)
        self.assertEqual(set(MessageRead.objects.filter(user=self.member).values_list('message_id', flat=True)), {self.message.pk, self.private_message.pk})

    def test_bulk_receipts_invalid_ids(self):
        for ids in (None, '1', [True], [0], [-1], ['1'], [1.0], [2**63], [1]*501):
            with self.subTest(ids=ids):
                with self.assertRaises(ValidationError):
                    mark_chat_as_read(self.member, self.public, message_ids=ids)

    def test_bulk_receipts_empty_and_limit(self):
        mark_chat_as_read(self.member, self.public, message_ids=[])
        self.assertFalse(MessageRead.objects.filter(message=self.message, user=self.member).exists())
        mark_chat_as_read(self.member, self.public, message_ids=[self.message.pk]*500)
        self.assertEqual(MessageRead.objects.filter(message=self.message, user=self.member).count(), 1)

    def test_bulk_receipts_denied(self):
        with self.assertRaises(PermissionDenied):
            mark_chat_as_read(self.admin, self.private, message_ids=[self.private_message.pk])

    def test_bulk_receipts_rollback(self):
        original = MessageRead.objects.bulk_create
        def fail_after_insert(*args, **kwargs):
            original(*args, **kwargs)
            raise IntegrityError('test conflict')
        with patch('messaging.services.MessageRead.objects.bulk_create', side_effect=fail_after_insert):
            with self.assertRaises(IntegrityError):
                mark_chat_as_read(self.member, self.public, message_ids=[self.message.pk])
        self.assertFalse(MessageRead.objects.filter(message=self.message, user=self.member).exists())

    # FORMS
    def test_private_form_valid_and_protected_fields(self):
        form = PrivateChatForm(data={'name':'  Name  ', 'participants':[self.member.pk], 'project':self.external_project.pk, 'is_private':False}, user=self.manager, project=self.project)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.instance.project_id, self.project.pk)
        self.assertTrue(form.instance.is_private)
        with self.assertRaises(NotImplementedError):
            form.save()

    def test_private_form_invalid_participants(self):
        for ids in ([], [self.manager.pk], [self.external_member.pk], [self.inactive_member.pk]):
            with self.subTest(ids=ids):
                form = PrivateChatForm(data={'participants':ids}, user=self.manager, project=self.project)
                self.assertFalse(form.is_valid())
                self.assertIn('participants', form.errors)

    def test_private_form_denied_and_creation_only(self):
        with self.assertRaises(PermissionDenied):
            PrivateChatForm(user=self.external_member, project=self.project)
        with self.assertRaises(ValueError):
            PrivateChatForm(user=self.manager, project=self.project, instance=self.private)

    def test_message_form_protected_fields(self):
        form = MessageForm(data={'content':'  Hello  ', 'sender':self.admin.pk, 'chat':self.external_chat.pk}, user=self.member, chat=self.public)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data['content'], 'Hello')
        self.assertEqual(form.instance.sender_id, self.member.pk)
        self.assertEqual(form.instance.chat_id, self.public.pk)
        with self.assertRaises(NotImplementedError):
            form.save()

    def test_message_form_invalid_content(self):
        for content in ('', '  ', 'x'*5001):
            with self.subTest(length=len(content)):
                self.assertFalse(MessageForm(data={'content':content}, user=self.member, chat=self.public).is_valid())

    def test_message_form_denied_and_creation_only(self):
        with self.assertRaises(PermissionDenied):
            MessageForm(user=self.admin, chat=self.private)
        with self.assertRaises(ValueError):
            MessageForm(user=self.manager, chat=self.public, instance=self.message)

    def test_receipt_form_normalization(self):
        form = ChatReadReceiptForm(data={'message_ids':json.dumps(['12','15','12','9223372036854775807'])})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data['message_ids'], [12,15,2**63-1])

    def test_receipt_form_invalid_ids(self):
        for ids in ({'id':'1'}, [1], [True], ['0'], ['-1'], ['1.5'], ['１２'], ['9223372036854775808'], ['1']*501):
            with self.subTest(ids=ids):
                self.assertFalse(ChatReadReceiptForm(data={'message_ids':json.dumps(ids)}).is_valid())
        self.assertFalse(ChatReadReceiptForm(data={'message_ids':'not JSON'}).is_valid())

    # VIEWS
    def test_chat_list_privacy(self):
        for actor, expected in ((self.member, {self.public.pk,self.private.pk}), (self.admin,{self.public.pk}), (self.other_member,{self.public.pk})):
            with self.subTest(actor=actor.pk):
                response = ChatList.as_view()(self.request(actor), project_id=self.project.pk)
                self.assertEqual(set(response.context_data['chats'].values_list('pk',flat=True)), expected)

    def test_chat_list_external_project_denied(self):
        with self.assertRaises(Http404):
            ChatList.as_view()(self.request(self.external_member), project_id=self.project.pk)

    def test_chat_detail_privacy_and_wrong_project(self):
        for actor, project_id in ((self.admin,self.project.pk), (self.other_member,self.project.pk), (self.member,self.external_project.pk)):
            with self.subTest(actor=actor.pk, project_id=project_id):
                with self.assertRaises(Http404):
                    ChatDetail.as_view()(self.request(actor), project_id=project_id, pk=self.private.pk)

    def test_chat_detail_authorized_messages(self):
        response = ChatDetail.as_view()(self.request(self.member), project_id=self.project.pk, pk=self.private.pk)
        self.assertEqual(list(response.context_data['chat_messages'].values_list('pk',flat=True)), [self.private_message.pk])

    def test_chat_detail_send(self):
        response = ChatDetail.as_view()(self.request(self.member,'POST',{'content':'New message','sender':self.admin.pk}), project_id=self.project.pk, pk=self.public.pk)
        self.assertEqual(response.status_code,302)
        self.assertTrue(Message.objects.filter(chat=self.public,sender=self.member,content='New message').exists())

    def test_chat_detail_invalid_message(self):
        response = ChatDetail.as_view()(self.request(self.member,'POST',{'content':' '}), project_id=self.project.pk, pk=self.public.pk)
        self.assertEqual(response.status_code,200)
        self.assertIn('content',response.context_data['message_form'].errors)

    def test_private_chat_view_create(self):
        response = ChatPrivateCreate.as_view()(self.request(self.member,'POST',{'name':'New private','participants':[self.other_member.pk]}), project_id=self.project.pk)
        self.assertEqual(response.status_code,302)
        chat = Chat.objects.get(project=self.project,name='New private')
        self.assertEqual(set(chat.participants.values_list('pk',flat=True)),{self.member.pk,self.other_member.pk})

    def test_read_view_success_and_invalid(self):
        for ids, status in (([str(self.message.pk)],200), ([True],400)):
            with self.subTest(status=status):
                response = ChatMarkAsRead.as_view()(self.request(self.member,'POST',{'message_ids':json.dumps(ids)}),project_id=self.project.pk,pk=self.public.pk)
                self.assertEqual(response.status_code,status)
                self.assertEqual(json.loads(response.content)['success'],status==200)

    def test_read_view_get_not_allowed(self):
        response = ChatMarkAsRead.as_view()(self.request(self.member),project_id=self.project.pk,pk=self.public.pk)
        self.assertEqual(response.status_code,405)

    def test_read_view_integrity_conflict(self):
        with patch('messaging.views.mark_chat_as_read',side_effect=IntegrityError('test conflict')):
            response = ChatMarkAsRead.as_view()(self.request(self.member,'POST',{'message_ids':json.dumps([str(self.message.pk)])}),project_id=self.project.pk,pk=self.public.pk)
        self.assertEqual(response.status_code,409)

    def test_read_view_private_denied(self):
        with self.assertRaises(Http404):
            ChatMarkAsRead.as_view()(self.request(self.admin,'POST',{'message_ids':json.dumps([str(self.private_message.pk)])}),project_id=self.project.pk,pk=self.private.pk)

    def test_anonymous_redirect(self):
        response = self.client.get(reverse('messaging:chat_detail',kwargs={'project_id':self.project.pk,'pk':self.public.pk}))
        self.assertEqual(response.status_code,302)

    # ADMIN
    def test_admin_read_only(self):
        request = self.request(self.admin)
        for cls, model in ((ChatAdmin,Chat),(MessageAdmin,Message),(MessageReadAdmin,MessageRead)):
            with self.subTest(model=model):
                instance = cls(model,admin.site)
                self.assertFalse(instance.has_add_permission(request))
                self.assertFalse(instance.has_change_permission(request))
                self.assertFalse(instance.has_delete_permission(request))
                self.assertEqual(instance.get_actions(request),{})

    def test_admin_private_data_hidden(self):
        request = self.request(self.admin)
        for cls, model, obj in ((ChatAdmin,Chat,self.private),(MessageAdmin,Message,self.private_message),(MessageReadAdmin,MessageRead,self.private_receipt)):
            with self.subTest(model=model):
                instance = cls(model,admin.site)
                self.assertFalse(instance.get_queryset(request).filter(pk=obj.pk).exists())
                self.assertFalse(instance.has_view_permission(request,obj))

    def test_admin_private_participant_access(self):
        chat = create_private_chat(self.admin,self.project,[self.member])
        message = send_message(self.member,chat,'Visible to participant')
        receipt = mark_message_as_read(self.admin,message)
        request = self.request(self.admin)
        for cls, model, obj in ((ChatAdmin,Chat,chat),(MessageAdmin,Message,message),(MessageReadAdmin,MessageRead,receipt)):
            with self.subTest(model=model):
                instance = cls(model,admin.site)
                self.assertTrue(instance.get_queryset(request).filter(pk=obj.pk).exists())
                self.assertTrue(instance.has_view_permission(request,obj))

    def test_admin_member_denied(self):
        request = self.request(self.member)
        for cls, model in ((ChatAdmin,Chat),(MessageAdmin,Message),(MessageReadAdmin,MessageRead)):
            instance = cls(model,admin.site)
            self.assertFalse(instance.has_module_permission(request))
            self.assertFalse(instance.get_queryset(request).exists())

    # SECURITY REGRESSIONS
    def test_project_access_loss_revokes_private_access(self):
        Assignment.objects.get(user=self.member,project=self.project).delete()
        with self.assertRaises(PermissionDenied):
            send_message(self.member,self.private,'Denied')
        self.assertFalse(get_unread_messages(self.member,self.private).exists())

    def test_current_actor_rejects_stale_session_version(self):
        actor = User.objects.get(pk=self.member.pk)
        self.revoke(actor)
        view = MessagingPersistenceMixin()
        view.request = self.request(actor)
        with self.assertRaises(PermissionDenied):
            view.get_current_actor()

    def test_services_reject_stale_actor(self):
        actor = User.objects.get(pk=self.member.pk)
        self.revoke(actor)
        for operation in (lambda:send_message(actor,self.public,'Denied'),lambda:create_private_chat(actor,self.project,[self.other_member]),lambda:mark_message_as_read(actor,self.message),lambda:mark_chat_as_read(actor,self.public,message_ids=[self.message.pk])):
            with self.assertRaises(PermissionDenied):
                operation()

    def test_service_revalidation_after_project_lock(self):
        from . import services
        actor = User.objects.get(pk=self.member.pk)
        original = services._get_current_project
        def revoke_after_lock(project):
            result = original(project)
            self.revoke(actor)
            return result
        count = Chat.objects.count()
        with patch('messaging.services._get_current_project',side_effect=revoke_after_lock):
            with self.assertRaises(PermissionDenied):
                create_private_chat(actor,self.project,[self.other_member])
        self.assertEqual(Chat.objects.count(),count)


from . import services as svc


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class MessagingServiceTests(TestCase):
    setUpTestData = classmethod(MessagingTests.setUpTestData.__func__)

    def test_unsaved_entities(self):
        for user in (User(), User(pk=self.member.pk)):
            with self.assertRaises(PermissionDenied):
                svc._get_current_user(user)
            self.assertFalse(get_unread_messages(user).exists())
        for chat in (object(), Chat(), Chat(pk=self.public.pk)):
            with self.assertRaises(ValidationError):
                svc._get_current_chat(self.member, chat)
            self.assertFalse(get_unread_messages(self.member, chat).exists())
        for message in (object(), Message(), Message(pk=self.message.pk)):
            with self.assertRaises(ValidationError):
                svc._get_current_message(self.member, message)

    def test_missing_current_user_and_project(self):
        actor = User.objects.get(pk=self.member.pk)
        actor.pk = 999999
        with self.assertRaises(PermissionDenied):
            svc._get_current_user(actor)
        project = Project.objects.get(pk=self.project.pk)
        project.pk = 999999
        with self.assertRaises(ValidationError):
            svc._get_current_project(project)

    def test_chat_project_disappears(self):
        with patch.object(Project.objects, 'select_for_update') as query:
            query.return_value.filter.return_value.first.return_value = None
            with self.assertRaises(ValidationError):
                svc._get_current_chat(self.member, self.public)

    def test_chat_access_disappears(self):
        with patch.object(Chat.objects, 'select_for_update') as query:
            query.return_value.filter.return_value.first.return_value = None
            with self.assertRaises(PermissionDenied):
                svc._get_current_chat(self.member, self.public)

    def test_public_chat_conflict_recovery(self):
        for existing in (None, self.public):
            with self.subTest(existing=existing):
                with patch.object(Chat.objects, 'select_for_update') as query, patch.object(Chat, 'full_clean'), patch.object(Chat, 'save', side_effect=IntegrityError('simulated conflict')):
                    query.return_value.filter.return_value.first.side_effect = [None, existing]
                    if existing is None:
                        with self.assertRaises(IntegrityError):
                            get_or_create_public_chat(self.project)
                    else:
                        self.assertEqual(get_or_create_public_chat(self.project), existing)

    def test_public_chat_conflict_invalid_participants(self):
        self.public.participants.add(self.member)
        with patch.object(Chat.objects, 'select_for_update') as query, patch.object(Chat, 'full_clean'), patch.object(Chat, 'save', side_effect=IntegrityError('simulated conflict')):
            query.return_value.filter.return_value.first.side_effect = [None, self.public]
            with self.assertRaises(ValidationError):
                get_or_create_public_chat(self.project)

    def test_private_chat_name_and_noniterable(self):
        self.assertEqual(create_private_chat(self.manager, self.project, [self.member], None).name, '')
        with self.assertRaises(ValidationError):
            create_private_chat(self.manager, self.project, 42)

    def test_private_chat_incomplete_participants_rollback(self):
        count = Chat.objects.count()
        with patch.object(type(self.private.participants), 'set', return_value=None):
            with self.assertRaises(ValidationError):
                create_private_chat(self.manager, self.project, [self.member])
        self.assertEqual(Chat.objects.count(), count)

    def test_private_chat_wrong_participants_rollback(self):
        count = Chat.objects.count()
        original = type(self.private.participants).set
        def wrong(manager, ids):
            return original(manager, [self.manager.pk, self.other_member.pk])
        with patch.object(type(self.private.participants), 'set', wrong):
            with self.assertRaises(ValidationError):
                create_private_chat(self.manager, self.project, [self.member])
        self.assertEqual(Chat.objects.count(), count)

    def test_private_chat_final_authorization_rollback(self):
        count = Chat.objects.count()
        with patch.object(svc, 'can_create_private_chat', side_effect=[True, False]):
            with self.assertRaises(PermissionDenied):
                create_private_chat(self.manager, self.project, [self.member])
        self.assertEqual(Chat.objects.count(), count)

    def test_private_chat_final_recipient_rollback(self):
        count = Chat.objects.count()
        with patch.object(svc, 'get_chat_assignable_users', side_effect=[User.objects.filter(pk=self.member.pk), User.objects.none()]):
            with self.assertRaises(ValidationError):
                create_private_chat(self.manager, self.project, [self.member])
        self.assertEqual(Chat.objects.count(), count)

    def test_send_final_authorization(self):
        count = Message.objects.count()
        with patch.object(svc, 'can_send_message', return_value=False):
            with self.assertRaises(PermissionDenied):
                send_message(self.member, self.public, 'Denied')
        self.assertEqual(Message.objects.count(), count)

    def test_individual_read_authorization(self):
        with patch.object(svc, 'can_read_message', return_value=False):
            with self.assertRaises(PermissionDenied):
                mark_message_as_read(self.member, self.message)
        self.assertFalse(MessageRead.objects.filter(message=self.message, user=self.member).exists())

    def test_individual_existing_receipt_chronology(self):
        MessageRead.objects.filter(pk=self.private_receipt.pk).update(read_at=self.private_message.timestamp-timedelta(seconds=1))
        with self.assertRaises(ValidationError):
            mark_message_as_read(self.member, self.private_message)

    def test_individual_new_receipt_chronology_rollback(self):
        original = MessageRead.save
        def early(receipt, *args, **kwargs):
            original(receipt, *args, **kwargs)
            receipt.read_at = self.message.timestamp-timedelta(seconds=1)
        with patch.object(MessageRead, 'save', early):
            with self.assertRaises(ValidationError):
                mark_message_as_read(self.member, self.message)
        self.assertFalse(MessageRead.objects.filter(message=self.message, user=self.member).exists())

    def test_individual_conflict_recovery(self):
        for mode in ('missing', 'valid', 'early', 'denied', 'own', 'wrong_chat'):
            with self.subTest(mode=mode):
                receipt = MessageRead(message=self.message, user=self.member, read_at=self.message.timestamp+timedelta(seconds=1))
                if mode == 'early':
                    receipt.read_at = self.message.timestamp-timedelta(seconds=1)
                recovered = Message.objects.get(pk=self.message.pk)
                if mode == 'own':
                    recovered.sender_id = self.member.pk
                if mode == 'wrong_chat':
                    recovered.chat_id = self.private.pk
                with patch.object(MessageRead.objects, 'filter') as query, patch.object(MessageRead, 'full_clean'), patch.object(MessageRead, 'save', side_effect=IntegrityError('simulated conflict')), patch.object(svc, '_get_current_message', side_effect=[self.message, self.message, recovered]), patch.object(svc, 'can_read_message', side_effect=[True, mode != 'denied']):
                    query.return_value.first.side_effect = [None, None if mode == 'missing' else receipt]
                    if mode == 'valid':
                        self.assertIs(mark_message_as_read(self.member, self.message), receipt)
                    else:
                        error = PermissionDenied if mode in ('denied', 'wrong_chat') else ValidationError if mode == 'early' else IntegrityError
                        with self.assertRaises(error):
                            mark_message_as_read(self.member, self.message)

    def test_individual_read_wrong_chat(self):
        wrong = Message.objects.get(pk=self.message.pk)
        wrong.chat_id = self.private.pk
        with patch.object(svc, '_get_current_message', side_effect=[self.message, wrong]):
            with self.assertRaises(PermissionDenied):
                mark_message_as_read(self.member, self.message)

    def test_bulk_read_authorization(self):
        for checks in ([False], [True, False]):
            with patch.object(svc, 'can_send_message', side_effect=checks):
                with self.assertRaises(PermissionDenied):
                    mark_chat_as_read(self.member, self.public, message_ids=[self.message.pk])
            self.assertFalse(MessageRead.objects.filter(message=self.message, user=self.member).exists())

    def test_bulk_read_incomplete_persistence(self):
        with patch.object(MessageRead.objects, 'bulk_create', return_value=[]):
            with self.assertRaises(ValidationError):
                mark_chat_as_read(self.member, self.public, message_ids=[self.message.pk])
        self.assertFalse(MessageRead.objects.filter(message=self.message, user=self.member).exists())

    def test_bulk_read_chronology_rollback(self):
        original = MessageRead.objects.bulk_create
        def early(receipts, **kwargs):
            result = original(receipts, **kwargs)
            MessageRead.objects.filter(message=self.message, user=self.member).update(read_at=self.message.timestamp-timedelta(seconds=1))
            return result
        with patch.object(MessageRead.objects, 'bulk_create', side_effect=early):
            with self.assertRaises(ValidationError):
                mark_chat_as_read(self.member, self.public, message_ids=[self.message.pk])
        self.assertFalse(MessageRead.objects.filter(message=self.message, user=self.member).exists())

    def test_unread_rejects_revoked_credentials(self):
        actor = User.objects.get(pk=self.member.pk)
        self.assertTrue(get_unread_messages(actor, self.public).exists())
        change_user_status(actor=self.manager, user_id=actor.pk, is_active=False)
        self.assertFalse(get_unread_messages(actor, self.public).exists())
        change_user_status(actor=self.manager, user_id=actor.pk, is_active=True)
        self.assertFalse(get_unread_messages(actor, self.public).exists())



# ==========================================================
# MESSAGING MODEL COVERAGE TESTS
# ==========================================================


class MessagingModelCoverageTests(TestCase):

    @classmethod
    def setUpTestData(cls):

        cls.manager = User.objects.create_user(
            username="messaging_coverage_manager",
            email="messaging_coverage_manager@example.com",
            password="SecurePassword123!",
            account_type=User.AccountType.MANAGER,
        )

        cls.member = User.objects.create_user(
            username="messaging_coverage_member",
            email="messaging_coverage_member@example.com",
            password="SecurePassword123!",
            account_type=User.AccountType.MEMBER,
            created_by=cls.manager,
        )

        cls.regular_role = Role.objects.create(
            code="COVERAGE_MESSAGING",
            name="Coverage Messaging",
            description="Role for messaging coverage tests.",
            is_active=True,
        )

        cls.project = create_project(
            project=Project(
                name="Messaging Coverage Project",
                description="Project for messaging coverage.",
                status=Project.Status.PLANNED,
                start_date=date(2026, 12, 1),
                end_date=date(2026, 12, 31),
                estimated_hours=100.0,
            ),
            user=cls.manager,
        )

        cls.assignment = Assignment(
            user=cls.member,
            role=cls.regular_role,
            project=cls.project,
        )

        cls.assignment.full_clean()

        cls.assignment.save()

        cls.public_chat = Chat.objects.get(
            project=cls.project,
            is_private=False,
        )

        cls.private_chat = create_private_chat(
            user=cls.manager,
            project=cls.project,
            participants=[cls.member],
            name="Coverage Private Chat",
        )

        cls.message = send_message(
            user=cls.manager,
            chat=cls.public_chat,
            content="Message for model coverage tests.",
        )

        cls.read_receipt = mark_message_as_read(
            user=cls.member,
            message=cls.message,
        )

    # ======================================================
    # CHAT FIELD NORMALIZATION
    # ======================================================

    def test_chat_normalization_preserves_non_string_values(self):

        for value in (None, 123):

            with self.subTest(value=value):

                chat = Chat(
                    project=self.project,
                    name=value,
                    is_private=True,
                )

                chat.normalize_fields()

                self.assertEqual(
                    chat.name,
                    value,
                )

    def test_chat_normalization_strips_whitespace(self):

        chat = Chat(
            project=self.project,
            name="  Coverage Chat  ",
            is_private=True,
        )

        chat.normalize_fields()

        self.assertEqual(
            chat.name,
            "Coverage Chat",
        )

    # ======================================================
    # CHAT MODEL VALIDATION
    # ======================================================

    def test_chat_clean_accepts_unpersisted_explicit_pk(self):

        nonexistent_pk = (
            Chat.objects
            .order_by("-pk")
            .first()
            .pk + 1
        )

        chat = Chat(
            pk=nonexistent_pk,
            project=self.project,
            name="Unpersisted Coverage Chat",
            is_private=True,
        )

        self.assertTrue(chat._state.adding)

        chat.clean()

        self.assertFalse(
            Chat.objects.filter(
                pk=nonexistent_pk,
            ).exists()
        )

    # ======================================================
    # CHAT STRING REPRESENTATION
    # ======================================================

    def test_public_chat_string_representation(self):

        expected = (
            f"Public - {self.project.name}"
        )

        self.assertEqual(
            str(self.public_chat),
            expected,
        )

    def test_named_private_chat_string_representation(self):

        expected = (
            f"{self.private_chat.name} "
            f"({self.private_chat.pk}) - "
            f"{self.project.name}"
        )

        self.assertEqual(
            str(self.private_chat),
            expected,
        )

    def test_unnamed_private_chat_string_representation(self):

        chat = create_private_chat(
            user=self.manager,
            project=self.project,
            participants=[self.member],
            name="",
        )

        self.assertEqual(
            chat.name,
            "",
        )

        expected = (
            f"Private Chat ({chat.pk}) - "
            f"{self.project.name}"
        )

        self.assertEqual(
            str(chat),
            expected,
        )

    # ======================================================
    # MESSAGE FIELD NORMALIZATION
    # ======================================================

    def test_message_normalization_preserves_non_string_values(self):

        for value in (None, 123):

            with self.subTest(value=value):

                message = Message(
                    chat=self.public_chat,
                    sender=self.manager,
                    content=value,
                )

                message.normalize_fields()

                self.assertEqual(
                    message.content,
                    value,
                )

    def test_message_normalization_strips_whitespace(self):

        message = Message(
            chat=self.public_chat,
            sender=self.manager,
            content="  Coverage Message  ",
        )

        message.normalize_fields()

        self.assertEqual(
            message.content,
            "Coverage Message",
        )

    # ======================================================
    # MESSAGE CONTENT VALIDATION
    # ======================================================

    def test_message_clean_rejects_non_string_content(self):

        invalid_values = (
            None,
            123,
            10.5,
            True,
            [],
            {},
        )

        for value in invalid_values:

            with self.subTest(value=value):

                message = Message(
                    chat=self.public_chat,
                    sender=self.manager,
                    content=value,
                )

                with self.assertRaises(
                    ValidationError
                ) as context:

                    message.clean()

                self.assertIn(
                    "content",
                    context.exception.message_dict,
                )

                self.assertIn(
                    "The message content must be text.",
                    context.exception.message_dict[
                        "content"
                    ],
                )

                self.assertIsNone(message.pk)

    # ======================================================
    # MESSAGE STRING REPRESENTATION
    # ======================================================

    def test_message_string_representation_truncates_content(self):

        expected = (
            f"{self.manager.username}: "
            f"{self.message.content[:20]}"
        )

        self.assertEqual(
            str(self.message),
            expected,
        )

        self.assertGreater(
            len(self.message.content),
            20,
        )

    def test_message_string_representation_preserves_short_content(self):

        message = Message(
            chat=self.public_chat,
            sender=self.manager,
            content="Hello",
        )

        self.assertEqual(
            str(message),
            f"{self.manager.username}: Hello",
        )

    # ======================================================
    # READ RECEIPT STRING REPRESENTATION
    # ======================================================

    def test_read_receipt_string_representation(self):

        expected = (
            f"Message {self.message.pk} "
            f"read by {self.member.username}"
        )

        self.assertEqual(
            str(self.read_receipt),
            expected,
        )

        self.assertEqual(
            self.read_receipt.message_id,
            self.message.pk,
        )

        self.assertEqual(
            self.read_receipt.user_id,
            self.member.pk,
        )


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class MessagingViewsCoverageTests(TestCase):
    setUpTestData = classmethod(MessagingTests.setUpTestData.__func__)
    request = MessagingTests.request

    def detail(self, method='GET', data=None):
        return ChatDetail.as_view()(self.request(self.member, method, data),
                                    project_id=self.project.pk, pk=self.public.pk)

    def private_create(self, method='GET', data=None):
        return ChatPrivateCreate.as_view()(self.request(self.member, method, data),
                                           project_id=self.project.pk)

    def test_current_actor_inactive_or_missing(self):
        view = MessagingPersistenceMixin()
        missing = User.objects.get(pk=self.member.pk)
        missing.pk = 999999
        for actor in (AnonymousUser(), self.inactive_member, missing):
            with self.subTest(actor=actor):
                view.request = self.request(actor)
                with self.assertRaises(PermissionDenied):
                    view.get_current_actor()

    def test_validation_mapping_and_rebuild(self):
        class SampleForm(coverage_forms.Form):
            content = coverage_forms.CharField()
            protected = coverage_forms.CharField(disabled=True, required=False)

        view = MessagingPersistenceMixin()
        form = SampleForm(data={'content': ''})
        self.assertFalse(form.is_valid())
        view.add_validation_errors(form, ValidationError({
            'content': ['Persistence error'],
            'protected': ['Protected error'],
            'unknown': ['Unknown error'],
        }))
        view.add_validation_errors(form, ValidationError('General error'))
        refreshed = view.rebuild_invalid_form(form)
        self.assertEqual(len(refreshed.errors['content']), 2)
        self.assertIn('Persistence error', refreshed.errors['content'])
        self.assertEqual(set(refreshed.non_field_errors()),
                         {'Protected error', 'Unknown error', 'General error'})
        self.assertNotIn('protected', refreshed.errors)

    def test_detail_queryset_and_context_without_explicit_actor(self):
        view = ChatDetail()
        view.setup(self.request(self.member), project_id=self.project.pk, pk=self.public.pk)
        self.assertEqual(set(view.get_queryset().values_list('pk', flat=True)),
                         {self.public.pk, self.private.pk})
        view.object = self.public
        context = view.get_context_data()
        self.assertTrue(context['can_send_message'])
        self.assertIsInstance(context['message_form'], MessageForm)
        self.assertEqual(set(u.pk for u in context['chat_participants']),
                         {self.manager.pk, self.member.pk, self.other_member.pk})

    def test_detail_context_without_send_permission(self):
        with patch('messaging.views.can_send_message', return_value=False):
            response = self.detail()
        self.assertFalse(response.context_data['can_send_message'])
        self.assertIsNone(response.context_data['message_form'])

    def test_message_persistence_validation_error(self):
        count = Message.objects.count()
        with patch('messaging.views.send_message', side_effect=ValidationError({'content': 'Rejected'})):
            response = self.detail('POST', {'content': 'New message'})
        self.assertEqual(response.status_code, 200)
        self.assertIn('Rejected', response.context_data['message_form'].errors['content'])
        self.assertEqual(Message.objects.count(), count)

    def test_message_persistence_integrity_error(self):
        count = Message.objects.count()
        with patch('messaging.views.send_message', side_effect=IntegrityError('conflict')):
            response = self.detail('POST', {'content': 'New message'})
        self.assertEqual(response.status_code, 200)
        self.assertIn('integrity conflict', str(response.context_data['message_form'].non_field_errors()))
        self.assertEqual(Message.objects.count(), count)

    def test_read_receipt_persistence_validation_error(self):
        with patch('messaging.views.mark_chat_as_read', side_effect=ValidationError({'message_ids': 'Rejected'})):
            response = ChatMarkAsRead.as_view()(
                self.request(self.member, 'POST', {'message_ids': json.dumps([str(self.message.pk)])}),
                project_id=self.project.pk, pk=self.public.pk)
        self.assertEqual(response.status_code, 400)
        payload = json.loads(response.content)
        self.assertFalse(payload['success'])
        self.assertEqual(payload['errors']['message_ids'][0]['message'], 'Rejected')
        self.assertFalse(MessageRead.objects.filter(message=self.message, user=self.member).exists())

    def test_private_create_authorization_recheck(self):
        view = ChatPrivateCreate()
        view.setup(self.request(self.member), project_id=self.project.pk)
        with patch('messaging.views.can_create_private_chat', return_value=False):
            with self.assertRaises(PermissionDenied):
                view.get_authorized_project(self.member)

    def test_private_create_get_and_invalid_form(self):
        response = self.private_create()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context_data['project'], self.project)
        self.assertEqual(response.context_data['project_id'], self.project.pk)
        response = self.private_create('POST', {'name': 'Invalid', 'participants': []})
        self.assertEqual(response.status_code, 200)
        self.assertIn('participants', response.context_data['form'].errors)
        self.assertFalse(Chat.objects.filter(project=self.project, name='Invalid').exists())

    def test_private_create_persistence_validation_error(self):
        count = Chat.objects.count()
        with patch('messaging.views.create_private_chat', side_effect=ValidationError({'participants': 'Unavailable'})):
            response = self.private_create('POST', {'name': 'New private', 'participants': [self.other_member.pk]})
        self.assertEqual(response.status_code, 200)
        self.assertIn('Unavailable', response.context_data['form'].errors['participants'])
        self.assertEqual(Chat.objects.count(), count)

    def test_private_create_persistence_integrity_error(self):
        count = Chat.objects.count()
        with patch('messaging.views.create_private_chat', side_effect=IntegrityError('conflict')):
            response = self.private_create('POST', {'name': 'New private', 'participants': [self.other_member.pk]})
        self.assertEqual(response.status_code, 200)
        self.assertIn('integrity conflict', str(response.context_data['form'].non_field_errors()))
        self.assertEqual(Chat.objects.count(), count)


# ==========================================================
# MESSAGING ADMIN COVERAGE TESTS
# ==========================================================


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class MessagingAdminCoverageTests(TestCase):
    setUpTestData = classmethod(MessagingTests.setUpTestData.__func__)
    request = MessagingTests.request

    def test_view_permission_denied(self):
        for actor in (AnonymousUser(), self.member, self.manager, self.inactive_member):
            for admin_class, model, obj in (
                (ChatAdmin, Chat, self.public),
                (MessageAdmin, Message, self.message),
                (MessageReadAdmin, MessageRead, self.private_receipt),
            ):
                with self.subTest(actor=actor, model=model):
                    instance = admin_class(model, admin.site)
                    request = self.request(actor)
                    self.assertFalse(instance.has_view_permission(request))
                    self.assertFalse(instance.has_view_permission(request, obj))

    def test_general_view_permission_for_superuser(self):
        request = self.request(self.admin)
        for admin_class, model in (
            (ChatAdmin, Chat),
            (MessageAdmin, Message),
            (MessageReadAdmin, MessageRead),
        ):
            with self.subTest(model=model):
                instance = admin_class(model, admin.site)
                self.assertTrue(instance.has_view_permission(request))

    def test_chat_participants_count(self):
        instance = ChatAdmin(Chat, admin.site)
        self.assertEqual(instance.participants_count(self.public), 'Project members')
        self.assertEqual(instance.participants_count(self.private), 2)

    def test_message_content_preview_boundaries(self):
        instance = MessageAdmin(Message, admin.site)
        for length in (1, 79, 80, 81, 5000):
            with self.subTest(length=length):
                content = 'x' * length
                message = Message(content=content)
                expected = content if length <= 80 else content[:80] + '...'
                self.assertEqual(instance.content_preview(message), expected)


# ==========================================================
# MESSAGING FORMS COVERAGE TESTS
# ==========================================================

@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class MessagingFormsCoverageTests(TestCase):
    setUpTestData = classmethod(MessagingTests.setUpTestData.__func__)

    def private_form(self):
        return PrivateChatForm(
            data={'name': 'Coverage chat', 'participants': [self.member.pk]},
            user=self.manager, project=self.project,
        )

    def test_scalar_model_validation_error(self):
        form = MessageForm(data={'content': 'Coverage message'},
                           user=self.member, chat=self.public)
        self.assertTrue(form.is_valid(), form.errors)
        form._update_errors(ValidationError('General model error'))
        self.assertIn('General model error', form.non_field_errors())

    def test_empty_participants_defensive_validation(self):
        form = self.private_form()
        form.cleaned_data = {'participants': User.objects.none()}
        with self.assertRaisesMessage(ValidationError, 'Select at least one participant.'):
            form.clean_participants()

    def test_self_participation_defensive_validation(self):
        form = self.private_form()
        form.cleaned_data = {'participants': User.objects.filter(pk=self.manager.pk)}
        with self.assertRaisesMessage(ValidationError, 'You are automatically included'):
            form.clean_participants()

    def test_participant_becomes_unavailable(self):
        form = self.private_form()
        with patch('messaging.forms.get_chat_assignable_users', return_value=User.objects.none()):
            self.assertFalse(form.is_valid())
        self.assertIn('One or more participants are no longer available.',
                      form.errors['participants'])

    def test_private_chat_authorization_recheck(self):
        form = self.private_form()
        count = Chat.objects.count()
        with patch('messaging.forms.can_create_private_chat', return_value=False):
            self.assertFalse(form.is_valid())
        self.assertIn('You are not allowed to create a private chat in this project.',
                      form.non_field_errors())
        self.assertEqual(Chat.objects.count(), count)

    def test_message_authorization_recheck(self):
        form = MessageForm(data={'content': 'Coverage message'},
                           user=self.member, chat=self.public)
        count = Message.objects.count()
        with patch('messaging.forms.can_send_message', return_value=False):
            self.assertFalse(form.is_valid())
        self.assertIn('You are not allowed to send messages to this conversation.',
                      form.non_field_errors())
        self.assertEqual(Message.objects.count(), count)
