import asyncio
import logging

from asyncio import TaskGroup
from typing import Optional, Callable, Coroutine, Any

from cryptography.x509 import ExtensionNotFound

from millegrilles_instance import Constantes as ConstantesInstance
from millegrilles_instance.Context import InstanceContext
from millegrilles_instance.Interfaces import MgbusHandlerInterface
from millegrilles_instance.Manager import InstanceManager
from millegrilles_messages.bus.BusContext import MilleGrillesBusContext, ForceTerminateExecution
from millegrilles_messages.messages import Constantes
from millegrilles_messages.bus.PikaChannel import MilleGrillesPikaChannel
from millegrilles_messages.bus.PikaQueue import MilleGrillesPikaQueueConsumer, RoutingKey
from millegrilles_messages.messages.MessagesModule import MessageWrapper

CONST_MGBUS_SHUTDOWN_TIMEOUT = 15  # Seconds to wait for the bus connector run task to stop


class MgbusHandler(MgbusHandlerInterface):
    """
    MQ access module
    """

    def __init__(self, manager: InstanceManager):
        super().__init__()
        self.__logger = logging.getLogger(__name__+'.'+self.__class__.__name__)
        self.__manager = manager
        self.__task_group: Optional[TaskGroup] = None
        # Channels created by register() and the connector run task - kept for unregister()
        self.__channels: list[MilleGrillesPikaChannel] = list()
        self.__bus_task: Optional[asyncio.Task] = None

    async def run(self):
        self.__logger.debug("MgbusHandler thread started")
        try:
            async with TaskGroup() as group:
                self.__task_group = group
                group.create_task(self.__stop_thread())
        except *Exception:  # Stop on any thread exception
            if self.__manager.context.stopping is False:
                self.__logger.exception("MgbusHandler Unhandled error, closing")
                self.__manager.context.stop()
                raise ForceTerminateExecution()
        self.__task_group = None
        self.__logger.debug("MgbusHandler thread done")

    async def __stop_thread(self):
        await self.__manager.context.wait()

    async def register(self):
        if self.__bus_task is not None and self.__bus_task.done() is False:
            raise RuntimeError('MQ bus is already registered')

        self.__logger.info("Register with the MQ Bus")

        context = self.__manager.context

        instance_id = context.instance_id
        niveau_securite = context.securite

        # RK uniquement 3.protege
        if niveau_securite == Constantes.SECURITE_SECURE:
            # Downgrade securite a 3.protege pour recevoir les commandes
            niveau_securite_ajuste = Constantes.SECURITE_PROTEGE
        else:
            niveau_securite_ajuste = niveau_securite

        channel_exclusive = create_exclusive_q_channel(context, self.on_exclusive_message)
        await self.__manager.context.bus_connector.add_channel(channel_exclusive)
        self.__channels.append(channel_exclusive)

        channel_requests = create_requests_channel(instance_id, niveau_securite_ajuste, context, self.on_request_message)
        await self.__manager.context.bus_connector.add_channel(channel_requests)
        self.__channels.append(channel_requests)

        if self.__task_group is None:
            raise TypeError("Task Group not initialized")

        # Start mgbus connector thread
        self.__bus_task = self.__task_group.create_task(self.__manager.context.bus_connector.run())

    async def unregister(self):
        """
        Arrêt gracieux du bus MQ: ferme les canaux du gestionnaire et arrête le
        connecteur (sans arrêter l'application). Le bus peut être rétabli par un
        appel ultérieur à register() - par exemple après le renouvellement du
        certificat manager (changement de runlevel), pour que la connexion MQ
        soit rétablie avec le nouveau certificat.
        """
        self.__logger.info("Unregister from the MQ Bus")

        try:
            bus_connector = self.__manager.context.bus_connector
        except Exception:
            bus_connector = None

        if bus_connector is not None:
            # Fermer les canaux du gestionnaire (cessation de la consommation, fermeture des files)
            for channel in self.__channels:
                try:
                    await bus_connector.remove_channel(channel)
                except Exception:
                    self.__logger.exception("Error removing MQ channel during unregister")
            self.__channels.clear()

            # Arrêter le connecteur et attendre la fin de sa tâche d'exécution
            if self.__bus_task is not None:
                try:
                    await bus_connector.shutdown()
                except Exception:
                    self.__logger.exception("Error during MQ bus connector shutdown")

                try:
                    await asyncio.wait_for(self.__bus_task, CONST_MGBUS_SHUTDOWN_TIMEOUT)
                except asyncio.TimeoutError:
                    self.__logger.warning("MQ bus connector did not stop in %d secs - cancelling" % CONST_MGBUS_SHUTDOWN_TIMEOUT)
                    self.__bus_task.cancel()
                    try:
                        await self.__bus_task
                    except asyncio.CancelledError:
                        pass
                    except Exception:
                        self.__logger.exception("Error while cancelling MQ bus connector task")
                except Exception:
                    self.__logger.exception("Error waiting for MQ bus connector task to complete")
                finally:
                    self.__bus_task = None

        self.__logger.info("Unregistered from the MQ Bus")

    async def on_exclusive_message(self, message: MessageWrapper):
        # Authorization check
        enveloppe = message.certificat
        if enveloppe is None:
            self.__logger.warning("No certificate provided on exclusive_message - ignoring")
            return None

        try:
            domaines = enveloppe.get_domaines
        except ExtensionNotFound:
            domaines = list()
        try:
            exchanges = enveloppe.get_exchanges
        except ExtensionNotFound:
            exchanges = list()

        action = message.routage['action']

        if (Constantes.DOMAINE_CORE_TOPOLOGIE in domaines and Constantes.SECURITE_PROTEGE in exchanges and
                action == ConstantesInstance.EVENEMENT_TOPOLOGIE_FICHEPUBLIQUE):
            return await self.__manager.update_fiche_publique(message)

        self.__logger.info("on_exclusive_message Ignoring unknown action %s" % action)

        return None

    async def on_application_message(self, message: MessageWrapper):
        # Authorization check
        action = message.routage['action']
        self.__logger.info("on_application_message Ignoring unknown action %s" % action)

    async def on_request_message(self, message: MessageWrapper):
        # Authorization check
        enveloppe = message.certificat
        try:
            delegation_globale = enveloppe.get_delegation_globale
        except ExtensionNotFound:
            delegation_globale = None

        action = message.routage['action']
        if delegation_globale == Constantes.DELEGATION_GLOBALE_PROPRIETAIRE:
            if action == ConstantesInstance.REQUETE_GET_PASSWORDS:
                return await self.__manager.get_instance_passwords(message)

        self.__logger.info("on_request_message Ignoring unknown action %s" % action)

        return None


def create_exclusive_q_channel(context: MilleGrillesBusContext,
                               on_message: Callable[[MessageWrapper], Coroutine[Any, Any, None]]) -> MilleGrillesPikaChannel:
    exclusive_q_channel = MilleGrillesPikaChannel(context, prefetch_count=20)
    exclusive_q = MilleGrillesPikaQueueConsumer(context, on_message, None, exclusive=True, arguments={'x-message-ttl': 60_000})

    exclusive_q.add_routing_key(RoutingKey(Constantes.SECURITE_PUBLIC,
                                           f'evenement.CoreTopologie.{ConstantesInstance.EVENEMENT_TOPOLOGIE_FICHEPUBLIQUE}'))

    exclusive_q_channel.add_queue(exclusive_q)

    return exclusive_q_channel


def create_requests_channel(instance_id: str, niveau_securite: str, context: InstanceContext,
                                on_message: Callable[[MessageWrapper], Coroutine[Any, Any, None]]) -> MilleGrillesPikaChannel:

    if niveau_securite == Constantes.SECURITE_SECURE:
        # Downgrade securite a 3.protege pour recevoir les commandes
        niveau_securite_ajuste = Constantes.SECURITE_PROTEGE
    else:
        niveau_securite_ajuste = niveau_securite

    q_channel = MilleGrillesPikaChannel(context, prefetch_count=3)
    q = MilleGrillesPikaQueueConsumer(context, on_message, f'instance/{instance_id}/requests', arguments={'x-message-ttl': 30_000})

    q.add_routing_key(RoutingKey(niveau_securite_ajuste, f'requete.instance.{instance_id}.{ConstantesInstance.REQUETE_GET_PASSWORDS}'))

    # if niveau_securite == Constantes.SECURITE_PROTEGE:
    #     q.add_routing_key(RoutingKey(Constantes.SECURITE_PROTEGE, f'commande.instance.{ConstantesInstance.COMMANDE_TRANSMETTRE_CATALOGUES}'))

    q_channel.add_queue(q)
    return q_channel
