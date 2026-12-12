# vim: sw=4 sts=4 et fileencoding=utf8 nomod
# Copyright 2026 Andrew Bettison

"""The ACS client for the Mailerlite online service.
"""

import csv
import logging
import os
import re
import sys
from collections import defaultdict
from requests.exceptions import HTTPError
from enum import StrEnum, auto, unique
from pydantic import BaseModel, ConfigDict

import acs.settings

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'mailerlite-python'))
import mailerlite as ML # from submodule
sys.path.pop(0)

@unique
class Status(StrEnum):
    ACTIVE = 'active'
    UNSUBSCRIBED = 'unsubscribed'
    UNCONFIRMED = 'unconfirmed'
    BOUNCED = 'bounced'
    JUNK = 'junk'

class Subscriber(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid')

    email: str
    name: str | None
    last_name: str | None
    status: Status

    def __str__(self):
        return f'{self.email:<40} {self.status:<12}   {self.name!r} / {self.last_name!r}'

re_email = re.compile(r'.*<([^<>\s]*)>\s*')

def clean_email(text):
    text = text.lower()
    if m := re_email.fullmatch(text): return m.group(1)
    return text

re_hyphen = re.compile(r' *(- *)+')
re_preserve_name = re.compile(r'(Le|Di)[A-Z][a-z]+')

def clean_name(text):
    if text is None:
        return None
    def fixpart(word, is_last):
        word = ''.join(c for c in word if not c.isdigit())
        word = word.strip()
        if word in ('BJ', 'PP', 'OAM', 'AO', 'QC', 'ACS', 'ASO', 'TEST'):
            return word
        if word.startswith('MacQ'):
            return word[:3] + word[3:].capitalize()
        word = word.capitalize()
        if word in ('Of',):
            return word.lower()
        if not is_last and word in ('Van', 'Von', 'Der', 'De', 'La', 'Le'):
            return word.lower()
        if word[:2] in ('Mc',) or (len(word) > 2 and word[1] in "'’´"):
            return word[:2] + word[2:].capitalize()
        return word
    def fixword(name, is_last):
        if not is_last and name == 'and': return '&'
        if name.startswith('(') and name.endswith(')'):
            return '(' + fixword(name[1:-1], is_last) + ')'
        if re_preserve_name.fullmatch(name): return name
        parts = list(filter(len, name.split('-')))
        return '-'.join(fixpart(parts[i], is_last and i == len(parts) - 1) for i in range(len(parts)))
    text = re_hyphen.sub('-', text)
    words = list(text.split())
    return ' '.join(filter(len, (fixword(words[i], i == len(words) - 1) for i in range(len(words)))))

class SubscriberDataset:
    '''A Subscriber Dataset contains a set of Subscriber objects indexed by email address.
    The index may contain None to indicate that it is known that no subscriber
    exists with the given email.
    '''
    def __init__(self, label):
        self.label = label
        self.subscriber_by_email = dict()

    def copy(self, op='copy'):
        c = type(self)(f'{self.label}.{op}')
        c.subscriber_by_email = dict(self.subscriber_by_email)
        return c

    def filter_in_status(self, statuses: set(Status)):
        desc = '|'.join(map(str, statuses))
        c = self.copy(f'filter({desc})')
        c.subscriber_by_email = dict((e, s) for e, s in self.subscriber_by_email.items() if s.status in statuses)
        return c

    def filter_out_status(self, statuses: set(Status)):
        desc = '&'.join(f'!{s}' for s in statuses)
        c = self.copy(f'filter({desc})')
        c.subscriber_by_email = dict((e, s) for e, s in self.subscriber_by_email.items() if s.status not in statuses)
        return c

    def read_from_csv(self, path, default_status):
        '''Fill the dataset with a subscriber CSV file exported from Mailerlite.
        '''
        read_count = 0
        with open(path, mode='r', encoding='utf-8') as file:
            try:
                for row in csv.DictReader(file):
                    email = clean_email(row['Subscriber'])
                    if email:
                        self.subscriber_by_email[email] = Subscriber(email=email,
                                                                     name=row['Name'],
                                                                     last_name=row['Last name'],
                                                                     status=row.get('Status', default_status))
                        read_count += 1
            except KeyError:
                logging.debug(f'row = {row!r}')
                raise
        logging.info(f'{self.label}: read {read_count} from {path!r}')
        return self

    def write_to_csv(self, path):
        write_count = 0
        rows = [('Subscriber', 'Name', 'Last name')]
        for email in sorted(self.subscriber_by_email):
            subscriber = self.subscriber_by_email[email]
            if subscriber is not None:
                rows.append((email, subscriber.name, subscriber.last_name, subscriber.status))
                write_count += 1
        with open(path, mode='w', encoding='utf-8') as file:
            csv.writer(file).writerows(rows)
        logging.info(f'{self.label}: wrote {write_count} to {path!r}')
        return self

    def clean(self):
        clean_count = 0
        c = self.copy(f'clean')
        for email, subscriber in self.subscriber_by_email.items():
            if subscriber is not None:
                cleaned = Subscriber(email=email,
                                     name=clean_name(subscriber.name),
                                     last_name=clean_name(subscriber.last_name),
                                     status=subscriber.status)
                c.subscriber_by_email[email] = cleaned
                if cleaned != subscriber:
                    clean_count += 1
        logging.info(f'{c.label}: cleaned {clean_count}')
        return c

    def remove(self, other):
        emails = list(self.subscriber_by_email)
        removed_count = 0
        c = self.copy(f'remove({other.label})')
        for email in emails:
            if email in other.subscriber_by_email:
                del c.subscriber_by_email[email]
                removed_count += 1
        logging.info(f'{c.label}: removed {removed_count}')
        return c

    def print_report(self):
        print(f'{self.label} ({len(self.subscriber_by_email)})')
        for email in sorted(self.subscriber_by_email):
            subscriber = self.subscriber_by_email[email]
            if subscriber is None:
                print(f'    {email:<50} DOES NOT EXIST')
            else:
                print(f'    {email:<50} {subscriber.name:<20} {subscriber.last_name}')
        print(flush=True)
        return self

    def print_summary(self):
        nonexistent_count = 0
        count_by_status = defaultdict(int)
        for subscriber in self.subscriber_by_email.values():
            if subscriber is None:
                nonexistent_count += 1
            else:
                count_by_status[subscriber.status] += 1
        print(f'{self.label} ({len(self.subscriber_by_email)})')
        print(f'   nonexistent = {nonexistent_count}')
        for status, count in count_by_status.items():
            print(f'   {status} = {count}')

    def merge(self, other, add=True, delete=True):
        add_count = 0
        update_count = 0
        delete_count = 0
        logging.info(f'{self.label}: merge from {other.label}')
        copy = self.copy(f'merge({other.label})')
        for email in sorted(other.subscriber_by_email):
            other_subscriber = other.subscriber_by_email[email]
            cur_subscriber = copy.subscriber_by_email.get(email)
            if other_subscriber is None:
                if delete:
                    logging.info(f'    {email:<40} DELETE')
                    copy.subscriber_by_email[email] = None
                    delete_count += 1
            elif cur_subscriber is None:
                if add:
                    logging.info(f'    {email:<40} ADD    {other_subscriber.name!r} / {other_subscriber.last_name!r}')
                    copy.subscriber_by_email[email] = other_subscriber
                    add_count += 1
            elif other_subscriber.name or other_subscriber.last_name:
                if not cur_subscriber.name and not cur_subscriber.last_name:
                    logging.info(f'    {email:<40} NAME   {other_subscriber.name!r} / {other_subscriber.last_name!r}')
                    copy.subscriber_by_email[email] = other_subscriber
                    update_count += 1
                elif (cur_subscriber.name, cur_subscriber.last_name) != (other_subscriber.name, other_subscriber.last_name):
                    name = cur_subscriber.name
                    last_name = cur_subscriber.last_name
                    diff_name = ''
                    diff_last_name = ''
                    self_amper_count = (1 if '&' in cur_subscriber.name else 0) + (1 if '&' in cur_subscriber.last_name else 0)
                    other_amper_count = (1 if '&' in other_subscriber.name else 0) + (1 if '&' in other_subscriber.last_name else 0)
                    if cur_subscriber.name != other_subscriber.name:
                        diff_name = f'->{other_subscriber.name!r}'
                    if cur_subscriber.last_name != other_subscriber.last_name:
                        diff_last_name = f'->{other_subscriber.last_name!r}'
                    if (diff_name or diff_last_name) and other_amper_count >= self_amper_count:
                        logging.info(f'    {email:<40} UPDATE {cur_subscriber.name!r}{diff_name} / {cur_subscriber.last_name!r}{diff_last_name}')
                        copy.subscriber_by_email[email] = other_subscriber
                        update_count += 1
        logging.info(f'    added {add_count}, updated {update_count}, deleted {delete_count}')
        return copy

class Client:
    def __init__(self, settings: acs.settings.Settings):
        self.settings = settings
        self.cache = SubscriberDataset('cache')
        self.got_all_subscribers = False
        self.client = ML.Client({'api_key': settings.mailerlite.api_key})

    @staticmethod
    def _make_subscriber(response_data):
        #logging.debug(f'response_data={response_data!r}')
        return Subscriber(email=    response_data['email'],
                          name=     response_data['fields']['name'],
                          last_name=response_data['fields']['last_name'],
                          status=   response_data['status'],
                         )

    def get_subscriber(self, email, force=False):
        '''Return None if subscriber does not exist.
        '''
        if not force and email in self.cache.subscriber_by_email:
            return self.cache.subscriber_by_email[email] # could be None
        try:
            response = self.client.subscribers.get(email)
            logging.debug(f'response = {response!r}')
            subscriber = self._make_subscriber(response['data']);
            assert subscriber.email == email
            logging.info(f'get    {subscriber.email} -> name:{subscriber.name!r} / last_name:{subscriber.last_name!r}')
        except HTTPError as e:
            if e.response.status_code != 404:
                logging.error(f'subscriber {email} error: {e}')
                raise
        self.cache.subscriber_by_email[email] = subscriber # could be None
        return subscriber

    def update_subscriber(self, subscriber) -> bool:
        '''Return True if the subscriber was changed.
        '''
        existing = self.get_subscriber(subscriber.email)
        if existing is None:
            logging.error(f'subscriber {subscriber.email}: not found')
            return False
        if existing == subscriber:
            logging.warning(f'already updated {subscriber.email}')
            return False
        logging.info(f'update {subscriber.email} name:{existing.name!r}->{subscriber.name!r} / last_name:{existing.last_name!r}->{subscriber.last_name!r}')
        if not self.settings.dry_run:
            # TODO: update status as well
            self.client.subscribers.update(subscriber.email, fields={'name': subscriber.name, 'last_name': subscriber.last_name})
        self.cache.subscriber_by_email[subscriber.email] = subscriber
        return True

    class SingleResult(StrEnum):
        UNCHANGED = 'unchanged'
        CREATED = 'created'
        UPDATED = 'updated'

    def create_update_subscriber(self, subscriber) -> SingleResult:
        existing = self.get_subscriber(subscriber.email)
        if existing is None:
            logging.info(f'create {subscriber.email} name:{subscriber.name!r} / last_name:{subscriber.last_name!r}')
        elif subscriber != existing:
            logging.info(f'update {subscriber.email} name:{existing.name!r}->{subscriber.name!r} / last_name:{existing.last_name!r}->{subscriber.last_name!r}')
        else:
            return self.SingleResult.UNCHANGED
        if not self.settings.dry_run:
            self.client.subscribers.create(subscriber.email, fields={'name': subscriber.name, 'last_name': subscriber.last_name})
        self.cache.subscriber_by_email[subscriber.email] = subscriber
        return self.SingleResult.CREATED if existing is None else self.SingleResult.UPDATED

    def get_subscribers(self, limit=None) -> [Subscriber]:
        cursor = None
        page = 0
        subscribers = list()
        while not self.got_all_subscribers:
            try:
                size = self.settings.mailerlite.page_size
                if limit is not None:
                    size = min(size, limit - len(subscribers))
                if size <= 0:
                    break
                page += 1
                logging.info(f'get subscriber list: page={page} size={size}')
                response = self.client.subscribers.list(limit=size, cursor=cursor)
                logging.debug(f'''len(response['data']) = {len(response['data'])}''')
                for data_item in response['data']:
                    subscriber = self._make_subscriber(data_item);
                    if subscriber.email not in self.cache.subscriber_by_email:
                        logging.debug(f'   add    {subscriber.email}')
                    elif subscriber != self.cache.subscriber_by_email[subscriber.email]:
                        logging.debug(f'   update {subscriber.email}')
                    self.cache.subscriber_by_email[subscriber.email] = subscriber
                    subscribers.append(subscriber)
                cursor = response['meta']['next_cursor']
                if cursor is None:
                    self.got_all_subscribers = True
            except HTTPError as e:
                logging.error(f'subscriber list error: {e}')
                raise
        return subscribers

    def clean_subscriber_names(self, limit=None):
        self.get_subscribers(limit)
        clean_count = 0
        unchanged_count = 0
        clean_cache = self.cache.clean()
        for email in sorted(self.cache.subscriber_by_email):
            subscriber = self.cache.subscriber_by_email[email]
            if subscriber is not None:
                clean_subscriber = clean_cache.subscriber_by_email[email]
                if subscriber != clean_subscriber:
                    clean_count += 1
                    if limit and clean_count > limit: break
                    self.update_subscriber(clean_subscriber)
                else:
                    unchanged_count += 1
        logging.info(f'cleaned {clean_count}, unchanged {unchanged_count}')

    class MultiResult:
        def __init__(self):
            self.created = SubscriberDataset('created')
            self.updated = SubscriberDataset('updated')

        @property
        def count(self):
            return len(self.created.subscriber_by_email) + len(self.updated.subscriber_by_email)

    def create_update_subscribers(self, dataset_to_create, limit=None) -> MultiResult:
        self.get_subscribers()
        result = self.MultiResult()
        for email in sorted(dataset_to_create.subscriber_by_email):
            create = dataset_to_create.subscriber_by_email[email]
            if create is not None:
                if limit and result.count >= limit: break
                match self.create_update_subscriber(create):
                    case self.SingleResult.UNCHANGED:
                        pass
                    case self.SingleResult.CREATED:
                        result.created.subscriber_by_email[email] = create
                    case self.SingleResult.UPDATED:
                        result.updated.subscriber_by_email[email] = create
        return result
