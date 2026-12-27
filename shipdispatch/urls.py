from django.urls import path
from . import views, support
app_name='shipdispatch'
urlpatterns=[path('login/',views.shipper_login,name='login'),path('logout/',views.shipper_logout,name='logout'),path('',views.home,name='home'),path('action/',views.action,name='action'),path('control/',views.control_home,name='control'),path('control/assisted/',views.assisted_action,name='assisted'),path('control/<int:pk>/',views.control_detail,name='detail'),path('photo/<int:pk>/',views.photo,name='photo'),path('manifest.webmanifest',views.manifest,name='manifest')]
urlpatterns += [path('delivery/',views.delivery_list,name='delivery'),path('control/remarks/',support.staff_inbox,name='remarks'),path('proof/<int:pk>/',views.delivery_photo,name='proof')]

urlpatterns += [path('support/',support.inbox,name='support'),path('support/counts/',support.counts,name='support_counts'),path('support/case/<int:pk>/',support.thread,name='support_thread'),path('support/voice/<int:pk>/',support.voice,name='support_voice')]

urlpatterns += [path('support/order/<int:pk>/',support.order_case,name='support_order')]

urlpatterns += [path('report/',support.report_picker,name='report_picker'), path('report/unassigned/<str:code>/',support.unassigned_case,name='support_unassigned')]

urlpatterns += [path('support/image/<int:pk>/',support.chat_image,name='support_image')]
urlpatterns += [path('support/case/<int:pk>/resolve/',support.quick_resolve,name='support_quick_resolve')]

# Mobile rider workflow, with a separate internal assistance / correction entry.
from . import rider_views
urlpatterns += [
    path('inbound/',rider_views.inbound_page,name='inbound'),
    path('workflow/lookup/',rider_views.lookup,name='workflow_lookup'),
    path('workflow/submit/',rider_views.submit,name='workflow_submit'),
    path('workflow/collection-lookup/',rider_views.collection_lookup,name='collection_lookup'),
    path('control/<int:pk>/rider/',rider_views.staff_page,name='staff_rider'),
]
from . import collection_views
urlpatterns += [path("collection/reorder/", collection_views.reorder, name="collection_reorder")]
# Replace the previous delivery page without changing its public URL or route name.
urlpatterns = [path('delivery/',rider_views.delivery_page,name='delivery') if p.name=='delivery' else p for p in urlpatterns]

from . import pickups
urlpatterns += [
    path('pickups/',pickups.rider_tasks,name='pickup_tasks'),
    path('pickups/photo/<int:pk>/',pickups.photo,name='pickup_photo'),
    path('control/pickups/',pickups.control,name='pickup_control'),
]
